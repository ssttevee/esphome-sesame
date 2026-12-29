#include "sesame.h"

#ifdef USE_ESP32

#include "esphome/core/hal.h"
#include "esphome/core/log.h"

#include <algorithm>
#include <cmath>
#include <string_view>

namespace esphome::sesame {

namespace espbt = esphome::esp32_ble_tracker;

using libsesame3bt::Sesame;
using libsesame3bt::core::History;
using libsesame3bt::core::result_t;
using libsesame3bt::core::state_t;
using libsesame3bt::core::Status;

#ifdef ESPHOME_LOG_TAG  // ESPHome 2026.10+
ESPHOME_LOG_TAG(TAG, "sesame");
#else
static constexpr const char *TAG = "sesame";
#endif

// Both entity helpers arrived in ESPHome 2026.11. Keep optional sensor values lazy.
#ifdef PUBLISH_STATE
#define SESAME_LOG_NAME LOG_STR_ARG(this->get_log_name())
#else
#define SESAME_LOG_NAME this->get_name().c_str()
#define PUBLISH_STATE(entity, value) \
  do { \
    if ((entity) != nullptr) \
      (entity)->publish_state(value); \
  } while (false)
#endif

static constexpr uint32_t DISCOVERY_TIMEOUT_MS = 10000;
static constexpr uint32_t LOGIN_TIMEOUT_MS = 10000;
static constexpr uint32_t FIRST_STATUS_TIMEOUT_MS = 10000;  // the lock reports its state right after the login
static constexpr uint32_t COMMAND_TIMEOUT_MS = 10000;
static constexpr uint32_t HISTORY_SETTLE_MS = 1000;
// Sessions in a row without a status: the third one pauses reconnects for 10 s, the seventh and later for 160 s.
static constexpr uint8_t BACKOFF_FAILURES = 3;
static constexpr uint8_t BACKOFF_MAX_FAILURES = 7;
static constexpr uint32_t BACKOFF_MS = 10000;
static constexpr uint32_t UPTIME_INTERVAL_S = 60;

// First byte of every packet: bit 0 starts a message, bits 1-2 are 0 (more follows), 1 (plain) or 2 (encrypted).
static constexpr uint8_t PACKET_KIND_MASK = 0x06;
static constexpr uint8_t PACKET_PLAIN = 0x02;
static constexpr uint8_t PACKET_START = 0x01;

SesameLock::SesameLock() : core_(*this) {
  this->core_.set_state_callback([this](auto &, state_t state) { this->on_core_state_(state); });
  this->core_.set_status_callback([this](auto &, const Status &status) { this->on_status_(status); });
}

void SesameLock::set_secret(Sesame::model_t model, const std::string &hex) {
  if (this->core_.begin(model) == result_t::success)
    this->core_.set_keys("", hex);  // setup() checks is_key_set()
}

void SesameLock::setup() {
  if (!this->core_.is_key_set()) {
    this->mark_failed();
    return;
  }
  this->history_enabled_ = this->last_operation_ != nullptr || this->operation_source_ != nullptr ||
                           this->operation_tag_ != nullptr || this->operation_time_ != nullptr;
  if (this->history_enabled_)
    this->core_.set_history_callback([this](auto &, const History &history) { this->on_history_(history); });
  PUBLISH_STATE(this->connection_sensor_, false);
  PUBLISH_STATE(this->reconnect_count_, 0);
}

void SesameLock::dump_config() {
  LOG_LOCK("", "Sesame 5 series", this);
  LOG_TEXT_SENSOR("  ", "Last Error", this->last_error_);
  LOG_TEXT_SENSOR("  ", "Last Operation", this->last_operation_);
  LOG_TEXT_SENSOR("  ", "Operation Source", this->operation_source_);
  LOG_TEXT_SENSOR("  ", "Operation Tag", this->operation_tag_);
  LOG_SENSOR("  ", "Operation Time", this->operation_time_);
  LOG_SENSOR("  ", "Position", this->position_);
  LOG_SENSOR("  ", "Target", this->target_);
  LOG_BINARY_SENSOR("  ", "Motor Stopped", this->motor_stopped_);
  LOG_BINARY_SENSOR("  ", "Clutch Failed", this->clutch_failed_);
  LOG_SENSOR("  ", "Battery Level", this->battery_pct_);
  LOG_SENSOR("  ", "Battery Voltage", this->battery_voltage_);
  LOG_SENSOR("  ", "Connection Uptime", this->connection_uptime_);
  LOG_SENSOR("  ", "Reconnect Count", this->reconnect_count_);
  LOG_BINARY_SENSOR("  ", "Battery Critical", this->battery_critical_);
  LOG_BINARY_SENSOR("  ", "Connection", this->connection_sensor_);
  if (this->is_failed())
    ESP_LOGE(TAG, "  Invalid secret");
}

void SesameLock::loop() {
  if (this->backoff_ms_ != 0 && millis() - this->backoff_started_ > this->backoff_ms_)
    this->end_backoff_();
  if (!this->linked_) {
    if (this->attempt_open_ && millis() - this->phase_started_ > DISCOVERY_TIMEOUT_MS)
      this->fail_("service discovery timeout");
    return;
  }
  // The client can also go down without an event for its nodes: BLE disabled, or its own disconnect timeout.
  if (!this->parent()->connected()) {
    this->reset_();
  } else if (this->command_failed_) {
    this->fail_("sending a command failed");
  } else if (!this->core_.is_session_active()) {
    if (millis() - this->phase_started_ > LOGIN_TIMEOUT_MS)
      this->fail_("login timeout");
  } else if (this->reported_ == lock::LOCK_STATE_NONE) {
    if (millis() - this->phase_started_ > FIRST_STATUS_TIMEOUT_MS)
      this->fail_("no status after login");
  } else if (this->pending_ != lock::LOCK_STATE_NONE && millis() - this->command_started_ > COMMAND_TIMEOUT_MS) {
    // Never sent again: a late unlock is worse than a lost one. The next session reports the real state.
    this->fail_("command not confirmed");
  } else if (this->history_due_ && !this->history_waiting_ && this->pending_ == lock::LOCK_STATE_NONE &&
             millis() - this->history_changed_ >= HISTORY_SETTLE_MS) {
    // One outstanding read. There is no request ID: if unanswered, wait until disconnect rather than retry.
    this->history_due_ = false;
    this->history_waiting_ = true;
    if (this->core_.request_history() != result_t::success)
      this->fail_("history request write failed");
  } else if (this->connection_uptime_ != nullptr && millis() - this->uptime_updated_ >= UPTIME_INTERVAL_S * 1000) {
    // Added up, because millis() wraps after 49 days.
    this->uptime_updated_ += UPTIME_INTERVAL_S * 1000;
    this->uptime_s_ += UPTIME_INTERVAL_S;
    this->connection_uptime_->publish_state(this->uptime_s_);
  }
}

void SesameLock::gattc_event_handler(esp_gattc_cb_event_t event, esp_gatt_if_t gattc_if,
                                     esp_ble_gattc_cb_param_t *param) {
  // BLEClient has already matched the interface and connection, and updated its own state.
  if (this->is_failed())
    return;
  switch (event) {
    case ESP_GATTC_OPEN_EVT:
      if (param->open.status == ESP_GATT_OK || param->open.status == ESP_GATT_ALREADY_OPEN) {
        this->attempt_open_ = true;
        this->phase_started_ = millis();
      }
      break;
    case ESP_GATTC_SEARCH_CMPL_EVT:
      if (!this->attempt_open_ || this->linked_)
        break;
      if (param->search_cmpl.status == ESP_GATT_OK) {
        this->subscribe_();
      } else {
        this->fail_("service discovery failed");
      }
      break;
    case ESP_GATTC_REG_FOR_NOTIFY_EVT:
      if (!this->linked_ || param->reg_for_notify.handle != this->rx_handle_)
        break;
      if (param->reg_for_notify.status != ESP_GATT_OK) {
        this->fail_("notification registration failed");
        break;
      }
      // BLEClientBase has just queued the CCCD write. Only handles are used from here on,
      // so let the client free its services.
      this->node_state = espbt::ClientState::ESTABLISHED;
      break;
    case ESP_GATTC_WRITE_DESCR_EVT:
      if (this->linked_ && param->write.handle == this->cccd_handle_ && param->write.status != ESP_GATT_OK)
        this->fail_("enabling notifications failed");
      break;
    case ESP_GATTC_WRITE_CHAR_EVT:
      // CONGESTED means sent, with the channel now full. After any other error the lock missed a packet
      // and the message counters no longer match.
      if (this->linked_ && param->write.handle == this->tx_handle_ && param->write.status != ESP_GATT_OK &&
          param->write.status != ESP_GATT_CONGESTED)
        this->fail_("write failed");
      break;
    case ESP_GATTC_NOTIFY_EVT:
      if (this->linked_ && param->notify.handle == this->rx_handle_)
        this->on_notify_(param->notify.value, param->notify.value_len);
      break;
    case ESP_GATTC_DISCONNECT_EVT:
    case ESP_GATTC_CLOSE_EVT:
      this->reset_();
      break;
    default:
      break;
  }
}

// ESPHome 2026.8+ tracks pending registrations. Earlier BLE clients use Bluedroid
// directly and rely on node_state to retain services until REG_FOR_NOTIFY.
static esp_err_t register_notifications(auto *client, uint16_t handle) {
  if constexpr (requires { client->register_for_notify(handle); }) {
    return client->register_for_notify(handle);
  } else {
    return esp_ble_gattc_register_for_notify(client->get_gattc_if(), client->get_remote_bda(), handle);
  }
}

void SesameLock::subscribe_() {
  const auto service = espbt::ESPBTUUID::from_uint16(0xFD81);
  auto *tx = this->parent()->get_characteristic(service, espbt::ESPBTUUID::from_raw(Sesame::TxUUID));
  auto *rx = this->parent()->get_characteristic(service, espbt::ESPBTUUID::from_raw(Sesame::RxUUID));
  auto *cccd = rx == nullptr ? nullptr : rx->get_descriptor(ESP_GATT_UUID_CHAR_CLIENT_CONFIG);
  if (tx == nullptr || cccd == nullptr) {
    this->fail_("not a Sesame, or incomplete service discovery");
    return;
  }
  // These objects are freed once the node is established; keep the handles only.
  this->tx_handle_ = tx->handle;
  this->rx_handle_ = rx->handle;
  this->cccd_handle_ = cccd->handle;
  this->phase_started_ = millis();
  this->linked_ = true;
  // BLEClientBase writes the CCCD on both paths.
  if (register_notifications(this->parent(), this->rx_handle_) != ESP_OK)
    this->fail_("notification registration failed");
}

void SesameLock::on_notify_(const uint8_t *data, uint16_t size) {
  if (size <= 1)
    return;
  // The core accepts any message in plain text, which would let an impostor fake a login or a lock state.
  // Only the initial nonce is legitimately plain.
  if (this->core_.get_state() == state_t::idle) {
    if (size < 3 || data[0] != (PACKET_START | PACKET_PLAIN) ||
        data[1] != static_cast<uint8_t>(Sesame::op_code_t::publish) ||
        data[2] != static_cast<uint8_t>(Sesame::item_code_t::initial))
      return;
  } else if ((data[0] & PACKET_KIND_MASK) == PACKET_PLAIN) {
    return;
  }
  // The history callback exposes decoded tag length, but not the enclosing message length.
  if (data[0] & PACKET_START)
    this->message_bytes_ = 0;
  this->message_bytes_ += size - 1;
  if (this->core_.on_received(reinterpret_cast<const std::byte *>(data), size) != result_t::success)
    this->fail_("protocol error, check the secret");
}

bool SesameLock::write_to_tx(const uint8_t *data, size_t size) {
  if (!this->linked_ || !this->parent()->connected())
    return false;
  return esp_ble_gattc_write_char(this->parent()->get_gattc_if(), this->parent()->get_conn_id(), this->tx_handle_, size,
                                  const_cast<uint8_t *>(data), ESP_GATT_WRITE_TYPE_NO_RSP,
                                  ESP_GATT_AUTH_REQ_NONE) == ESP_OK;
}

void SesameLock::control(const lock::LockCall &call) {
  const auto &target = call.get_state();
  if (!target.has_value() || (*target != lock::LOCK_STATE_LOCKED && *target != lock::LOCK_STATE_UNLOCKED))
    return;
  if (!this->linked_ || this->command_failed_ || !this->parent()->connected() || !this->core_.is_session_active()) {
    ESP_LOGW(TAG, "[%s] Not connected, command dropped", SESAME_LOG_NAME);
    return;
  }
  // The new state is published when the lock reports it.
  const auto result =
      *target == lock::LOCK_STATE_LOCKED ? this->core_.lock(this->history_tag_) : this->core_.unlock(this->history_tag_);
  // An automation may have called this from inside a core callback, so loop() drops the link.
  if (result != result_t::success) {
    this->command_failed_ = true;
  } else if (this->pending_ == lock::LOCK_STATE_NONE && *target == this->reported_) {
    return;  // Only a genuinely redundant command can be silent. A reversal still needs confirmation.
  } else if (*target != this->pending_) {
    this->pending_ = *target;
    this->command_started_ = millis();
  }
}

void SesameLock::on_core_state_(state_t state) {
  ESP_LOGD(TAG, "[%s] Session state %s", SESAME_LOG_NAME,
           state == state_t::active ? "active" : state == state_t::authenticating ? "authenticating" : "idle");
  if (state == state_t::active) {
    this->phase_started_ = this->uptime_updated_ = millis();
    this->uptime_s_ = 0;
    PUBLISH_STATE(this->connection_uptime_, 0);
    if (this->had_session_) {
      this->reconnects_++;
      PUBLISH_STATE(this->reconnect_count_, this->reconnects_);
    }
    this->had_session_ = true;
  } else if (state == state_t::idle) {
    PUBLISH_STATE(this->connection_uptime_, NAN);
  }
  PUBLISH_STATE(this->connection_sensor_, state == state_t::active);
}

void SesameLock::on_status_(const Status &status) {
  if (!this->core_.is_session_active())
    return;
  this->failures_ = 0;
  this->end_backoff_();
  // Before anything is published: automations may send a command from here.
  const auto previous = this->reported_;
  if (status.is_critical()) {
    this->reported_ = lock::LOCK_STATE_JAMMED;
  } else {
    // OS3 Status defines in_unlock() as !in_lock(). Neither motor stop nor target is an endpoint indicator.
    this->reported_ = status.in_lock() ? lock::LOCK_STATE_LOCKED : lock::LOCK_STATE_UNLOCKED;
  }
  if (this->reported_ == this->pending_ || this->reported_ == lock::LOCK_STATE_JAMMED)
    this->pending_ = lock::LOCK_STATE_NONE;
  if (this->history_enabled_ && previous != this->reported_) {
    this->history_due_ = true;
    this->history_changed_ = millis();
  }
  PUBLISH_STATE(this->battery_pct_, status.battery_pct());
  PUBLISH_STATE(this->battery_voltage_, status.voltage());
  PUBLISH_STATE(this->battery_critical_, status.battery_critical());
  PUBLISH_STATE(this->position_, status.position());
  PUBLISH_STATE(this->target_, status.target());
  PUBLISH_STATE(this->motor_stopped_, status.stopped());
  PUBLISH_STATE(this->clutch_failed_, status.is_clutch_failed());
  this->publish_state(this->reported_);
}

namespace {
struct Operation {
  const char *action;
  const char *source;
};

// The record describes an event, not necessarily the cause of the most recent state change.
Operation describe_operation(Sesame::history_type_t type) {
  using Type = Sesame::history_type_t;
  switch (type) {
    case Type::ble_lock: return {"lock", "BLE"};
    case Type::ble_unlock: return {"unlock", "BLE"};
    case Type::wm2_lock: return {"lock", "WM2"};
    case Type::wm2_unlock: return {"unlock", "WM2"};
    case Type::web_lock: return {"lock", "web"};
    case Type::web_unlock: return {"unlock", "web"};
    case Type::autolock: return {"lock", "auto-lock"};
    case Type::manual_locked: return {"lock", "manual"};
    case Type::manual_unlocked: return {"unlock", "manual"};
    case Type::manual_else: return {"other", "manual"};
    case Type::drive_locked: return {"locked", "motor"};
    case Type::drive_unlocked: return {"unlocked", "motor"};
    case Type::drive_failed: return {"failed", "motor"};
    default: return {nullptr, nullptr};  // not a known lock operation
  }
}

const char *tag_source(libsesame3bt::history_tag_type_t type) {
  using Type = libsesame3bt::history_tag_type_t;
  switch (type) {
    case Type::nfc_card: return "NFC card";
    case Type::fingerprint: return "fingerprint";
    case Type::password: return "password";
    case Type::face: return "face";
    case Type::palm_vein: return "palm vein";
    case Type::touch_pro_lock: return "Touch Pro";
    case Type::touch_lock: return "Touch";
    case Type::open_sensor: return "Open Sensor";
    case Type::face_pro_lock: return "Face Pro";
    case Type::face_lock: return "Face";
    case Type::remote: return "Remote";
    case Type::remote_nano: return "Remote Nano";
    case Type::biz_user: return "Biz user";
    case Type::web_api: return "web API";
    case Type::android_ble: return "Android BLE";
    case Type::ios_ble: return "iOS BLE";
    case Type::android_wifi: return "Android Wi-Fi";
    case Type::ios_wifi: return "iOS Wi-Fi";
    default: return "unknown";
  }
}
}  // namespace

void SesameLock::on_history_(const History &history) {
  if (!this->history_waiting_ || !this->core_.is_session_active())
    return;
  this->history_waiting_ = false;
  if (history.result != Sesame::result_code_t::success || history.time <= 0 || history.time < this->last_history_time_ ||
      (history.time == this->last_history_time_ && history.record_id <= this->last_history_id_))
    return;
  auto operation = describe_operation(history.type);
  if (operation.action == nullptr)
    return;
  this->last_history_time_ = history.time;
  this->last_history_id_ = history.record_id;
  // Only command records carry attribution. The core can interpret trailing zero padding as an NFC tag.
  std::string_view tag;
  using Type = Sesame::history_type_t;
  if (history.type == Type::ble_lock || history.type == Type::ble_unlock || history.type == Type::wm2_lock ||
      history.type == Type::wm2_unlock || history.type == Type::web_lock || history.type == Type::web_unlock) {
    tag = {history.tag, history.tag_len};
    if (history.history_tag_type.has_value()) {
      if (*history.history_tag_type == libsesame3bt::history_tag_type_t::nfc_card &&
          tag.find_first_not_of('0') == std::string_view::npos)
        tag = {};
      else
        operation.source = tag_source(*history.history_tag_type);
    } else {
      // The core caps text to the model maximum but not to the actual bytes in a short response.
      constexpr size_t OVERHEAD = sizeof(Sesame::message_header_t) + sizeof(Sesame::response_history_5_t) +
                                  1 + Sesame::CMAC_TAG_SIZE;
      if (OVERHEAD + tag.size() > this->message_bytes_ ||
          std::any_of(tag.begin(), tag.end(), [](unsigned char c) { return c < 0x20 || c == 0x7f; }))
        tag = {};
    }
  }
  PUBLISH_STATE(this->operation_source_, operation.source);
  if (this->operation_tag_ != nullptr)
    this->operation_tag_->publish_state(tag.empty() ? "" : tag.data(), tag.size());
  PUBLISH_STATE(this->operation_time_, history.time);
  PUBLISH_STATE(this->last_operation_, operation.action);
}

void SesameLock::count_failure_() {
  // Disabling the client also ends a session early.
  if (!this->backoff_enabled_ || !this->parent()->enabled)
    return;
  if (this->failures_ < BACKOFF_MAX_FAILURES)
    this->failures_++;
  if (this->failures_ < BACKOFF_FAILURES)
    return;
  this->backoff_ms_ = BACKOFF_MS << (this->failures_ - BACKOFF_FAILURES);
  this->backoff_started_ = millis();
  // Unlike set_enabled(), this neither overrides nor shows up in the user's client switch.
  this->parent()->set_auto_connect(false);
  ESP_LOGW(TAG, "[%s] Repeated failures, next connection in %u s", SESAME_LOG_NAME,
           static_cast<unsigned>(this->backoff_ms_ / 1000));
}

void SesameLock::end_backoff_() {
  if (this->backoff_ms_ == 0)
    return;
  this->backoff_ms_ = 0;
  this->parent()->set_auto_connect(true);
}

void SesameLock::reset_() {
  // A single attempt may result in fail_(), DISCONNECT, and CLOSE.
  if (this->attempt_open_ && this->reported_ == lock::LOCK_STATE_NONE)
    this->count_failure_();
  this->attempt_open_ = false;
  this->linked_ = false;
  this->command_failed_ = false;
  this->history_due_ = false;
  this->history_waiting_ = false;
  this->core_.on_disconnected();
  this->pending_ = lock::LOCK_STATE_NONE;
  if (this->reported_ == lock::LOCK_STATE_NONE)
    return;
  this->reported_ = lock::LOCK_STATE_NONE;
  this->publish_state(lock::LOCK_STATE_NONE);
  PUBLISH_STATE(this->battery_pct_, NAN);
  PUBLISH_STATE(this->battery_voltage_, NAN);
  PUBLISH_STATE(this->position_, NAN);
  PUBLISH_STATE(this->target_, NAN);
  if (this->motor_stopped_ != nullptr)
    this->motor_stopped_->invalidate_state();
  if (this->clutch_failed_ != nullptr)
    this->clutch_failed_->invalidate_state();
  if (this->battery_critical_ != nullptr)
    this->battery_critical_->invalidate_state();
}

void SesameLock::fail_(const char *reason) {
  ESP_LOGW(TAG, "[%s] Disconnecting: %s", SESAME_LOG_NAME, reason);
  this->reset_();
  this->parent()->disconnect();
  PUBLISH_STATE(this->last_error_, reason);
}

}  // namespace esphome::sesame

#endif  // USE_ESP32
