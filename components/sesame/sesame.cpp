#include "sesame.h"

#ifdef USE_ESP32

#include "esphome/core/hal.h"
#include "esphome/core/log.h"

#include <cmath>

namespace esphome::sesame {

namespace espbt = esphome::esp32_ble_tracker;

using libsesame3bt::Sesame;
using libsesame3bt::core::result_t;
using libsesame3bt::core::state_t;
using libsesame3bt::core::Status;

ESPHOME_LOG_TAG(TAG, "sesame");

static constexpr uint32_t DISCOVERY_TIMEOUT_MS = 10000;
static constexpr uint32_t LOGIN_TIMEOUT_MS = 10000;
static constexpr uint32_t FIRST_STATUS_TIMEOUT_MS = 10000;  // the lock reports its state right after the login
static constexpr uint32_t COMMAND_TIMEOUT_MS = 10000;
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
  PUBLISH_STATE(this->connection_sensor_, false);
  PUBLISH_STATE(this->reconnect_count_, 0);
}

void SesameLock::dump_config() {
  LOG_LOCK("", "Sesame 5 series", this);
  LOG_TEXT_SENSOR("  ", "Last Error", this->last_error_);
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
  // Holds the service release until the registration completes, then BLEClientBase writes the CCCD.
  if (this->parent()->register_for_notify(this->rx_handle_) != ESP_OK)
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
    ESP_LOGW(TAG, "[%s] Not connected, command dropped", LOG_STR_ARG(this->get_log_name()));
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
  ESP_LOGD(TAG, "[%s] Session state %s", LOG_STR_ARG(this->get_log_name()),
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
  if (status.is_critical()) {
    this->reported_ = lock::LOCK_STATE_JAMMED;
  } else {
    // OS3 Status defines in_unlock() as !in_lock(). Neither motor stop nor target is an endpoint indicator.
    this->reported_ = status.in_lock() ? lock::LOCK_STATE_LOCKED : lock::LOCK_STATE_UNLOCKED;
  }
  if (this->reported_ == this->pending_ || this->reported_ == lock::LOCK_STATE_JAMMED)
    this->pending_ = lock::LOCK_STATE_NONE;
  PUBLISH_STATE(this->battery_pct_, status.battery_pct());
  PUBLISH_STATE(this->battery_voltage_, status.voltage());
  PUBLISH_STATE(this->battery_critical_, status.battery_critical());
  PUBLISH_STATE(this->position_, status.position());
  PUBLISH_STATE(this->target_, status.target());
  PUBLISH_STATE(this->motor_stopped_, status.stopped());
  PUBLISH_STATE(this->clutch_failed_, status.is_clutch_failed());
  this->publish_state(this->reported_);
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
  ESP_LOGW(TAG, "[%s] Repeated failures, next connection in %u s", LOG_STR_ARG(this->get_log_name()),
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
  ESP_LOGW(TAG, "[%s] Disconnecting: %s", LOG_STR_ARG(this->get_log_name()), reason);
  this->reset_();
  this->parent()->disconnect();
  PUBLISH_STATE(this->last_error_, reason);
}

}  // namespace esphome::sesame

#endif  // USE_ESP32
