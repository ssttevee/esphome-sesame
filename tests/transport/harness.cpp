// Drives SesameLock behind ESPHome's real BLEClient. Only Bluedroid, FreeRTOS and
// the ESPHome scheduler/logger/entity plumbing are fakes, all in this file.
// Reads one command per line, prints what happened, then "rc 0".
#include "sesame.h"

#include <cstdarg>
#include <cstdio>
#include <iostream>
#include <map>
#include <sstream>

using namespace esphome;

static uint32_t now_ms = 1000;
static std::map<std::string, int> fail_next;

static bool take_failure(const std::string &name) {
  auto it = fail_next.find(name);
  if (it == fail_next.end() || it->second == 0)
    return false;
  it->second--;
  return true;
}

// ---- GATT table: service FD81 with TX 0x10, RX 0x12 and the CCCD 0x13

static constexpr uint16_t CONN = 3, TX = 0x10, RX = 0x12, CCCD = 0x13;
static constexpr esp_gatt_if_t IF = 5;
static bool has_service = true, has_tx = true, has_rx = true, has_cccd = true;
static bool cache_valid = false;

static esp_bt_uuid_t uuid16(uint16_t value) {
  esp_bt_uuid_t uuid{};
  uuid.len = ESP_UUID_LEN_16;
  uuid.uuid.uuid16 = value;
  return uuid;
}

static esp_bt_uuid_t uuid_sesame(uint8_t index) {
  // 1686000x-a5ae-9856-b6d3-dbb4c676993e, little endian
  const uint8_t raw[16] = {0x3e, 0x99, 0x76, 0xc6, 0xb4, 0xdb, 0xd3, 0xb6,
                           0x56, 0x98, 0xae, 0xa5, index, 0x00, 0x86, 0x16};
  esp_bt_uuid_t uuid{};
  uuid.len = ESP_UUID_LEN_128;
  memcpy(uuid.uuid.uuid128, raw, 16);
  return uuid;
}

static void require_cache(const char *who) {
  if (!cache_valid) {
    fprintf(stderr, "%s walked a released GATT cache\n", who);
    abort();
  }
}

static std::string hex(const uint8_t *data, size_t size) {
  std::string out;
  char buf[3];
  for (size_t i = 0; i < size; i++) {
    snprintf(buf, sizeof(buf), "%02x", data[i]);
    out += buf;
  }
  return out;
}

extern "C" {
esp_err_t esp_ble_gattc_app_register(uint16_t) { return ESP_OK; }
esp_err_t esp_ble_gattc_open(esp_gatt_if_t, esp_bd_addr_t, esp_ble_addr_type_t, bool) { return ESP_OK; }
esp_err_t esp_ble_gattc_close(esp_gatt_if_t, uint16_t) {
  puts("close");
  return ESP_OK;
}
esp_err_t esp_ble_gattc_send_mtu_req(esp_gatt_if_t, uint16_t) { return ESP_OK; }
esp_err_t esp_ble_gattc_search_service(esp_gatt_if_t, uint16_t, esp_bt_uuid_t *) { return ESP_OK; }
esp_err_t esp_ble_gattc_cache_clean(esp_bd_addr_t) {
  cache_valid = false;
  puts("cache_clean");
  return ESP_OK;
}
esp_err_t esp_ble_gattc_register_for_notify(esp_gatt_if_t gattc_if, esp_bd_addr_t, uint16_t handle) {
  if (take_failure("register"))
    return ESP_FAIL;
  printf("register %x if %d\n", handle, gattc_if);
  return ESP_OK;
}
esp_gatt_status_t esp_ble_gattc_get_all_char(esp_gatt_if_t, uint16_t, uint16_t start, uint16_t end,
                                             esp_gattc_char_elem_t *result, uint16_t *count, uint16_t offset) {
  require_cache("get_all_char");
  std::vector<esp_gattc_char_elem_t> all;
  if (has_tx)
    all.push_back({TX, ESP_GATT_CHAR_PROP_BIT_WRITE_NR, uuid_sesame(2)});
  if (has_rx)
    all.push_back({RX, ESP_GATT_CHAR_PROP_BIT_NOTIFY, uuid_sesame(3)});
  std::erase_if(all, [&](auto &c) { return c.char_handle < start || c.char_handle > end; });
  if (offset >= all.size())
    return ESP_GATT_NOT_FOUND;
  *result = all[offset];
  *count = 1;
  return ESP_GATT_OK;
}
esp_gatt_status_t esp_ble_gattc_get_all_descr(esp_gatt_if_t, uint16_t, uint16_t handle, esp_gattc_descr_elem_t *result,
                                              uint16_t *count, uint16_t offset) {
  require_cache("get_all_descr");
  if (handle != RX || !has_cccd || offset > 0)
    return ESP_GATT_NOT_FOUND;
  *result = {CCCD, uuid16(ESP_GATT_UUID_CHAR_CLIENT_CONFIG)};
  *count = 1;
  return ESP_GATT_OK;
}
esp_gatt_status_t esp_ble_gattc_get_descr_by_char_handle(esp_gatt_if_t, uint16_t, uint16_t handle, esp_bt_uuid_t,
                                                         esp_gattc_descr_elem_t *result, uint16_t *count) {
  return esp_ble_gattc_get_all_descr(0, 0, handle, result, count, 0);
}
esp_err_t esp_ble_gattc_write_char_descr(esp_gatt_if_t, uint16_t, uint16_t handle, uint16_t size, uint8_t *value,
                                         esp_gatt_write_type_t type, esp_gatt_auth_req_t) {
  printf("descr %x %s type %d\n", handle, hex(value, size).c_str(), type);
  return ESP_OK;
}
esp_err_t esp_ble_gattc_write_char(esp_gatt_if_t gattc_if, uint16_t conn, uint16_t handle, uint16_t size,
                                   uint8_t *value, esp_gatt_write_type_t type, esp_gatt_auth_req_t) {
  if (take_failure("write"))
    return ESP_FAIL;
  if (gattc_if != IF || conn != CONN || handle != TX || type != ESP_GATT_WRITE_TYPE_NO_RSP) {
    printf("bad write if %d conn %d handle %x type %d\n", gattc_if, conn, handle, type);
    return ESP_FAIL;
  }
  printf("0 tx %s\n", hex(value, size).c_str());
  return ESP_OK;
}
esp_err_t esp_ble_gap_update_conn_params(esp_ble_conn_update_params_t *) { return ESP_OK; }
esp_err_t esp_ble_gap_set_prefer_conn_params(esp_bd_addr_t, uint16_t, uint16_t, uint16_t, uint16_t) { return ESP_OK; }
esp_err_t esp_ble_gap_security_rsp(esp_bd_addr_t, bool) { return ESP_OK; }
esp_err_t esp_ble_set_encryption(esp_bd_addr_t, esp_ble_sec_act_t) { return ESP_OK; }
int64_t esp_timer_get_time() { return now_ms * 1000LL; }
}

// ---- ESPHome core pieces that need the whole application

static std::string logs;

namespace esphome {
esp32_ble::ESP32BLE ble;
namespace esp32_ble {
ESP32BLE *global_ble = &ble;
}
namespace esp32_ble_tracker {
void ESP32BLETracker::setup() {}
void ESP32BLETracker::loop() {}
void ESP32BLETracker::dump_config() {}
float ESP32BLETracker::get_setup_priority() const { return 0; }
static ESP32BLETracker tracker;
ESP32BLETracker *global_esp32_ble_tracker = &tracker;
void ESP32BLETracker::print_bt_device_info(const ESPBTDevice &) {}
}  // namespace esp32_ble_tracker
namespace esp32 {
bool ESP32PreferenceBackend::save(const uint8_t *, size_t) { return true; }
}  // namespace esp32

uint32_t millis() { return now_ms; }

void Component::setup() {}
void Component::loop() {}
void Component::dump_config() {}
void Component::call_setup() { this->setup(); }
bool Component::can_proceed() { return true; }
float Component::get_setup_priority() const { return setup_priority::DATA; }
void Component::mark_failed() { this->set_component_state_(COMPONENT_STATE_FAILED); }
void Component::disable_loop() { this->set_component_state_(COMPONENT_STATE_LOOP_DONE); }
void Component::enable_loop_slow_path_() { this->set_component_state_(COMPONENT_STATE_LOOP); }

StringRef EntityBase::get_unit_of_measurement_ref() const { return StringRef(""); }
void log_entity_device_class(const char *, const char *, const EntityBase &) {}
bool log_entity_header(const char *, const char *, const char *, const EntityBase *obj) { return obj != nullptr; }

void esp_log_printf_(int, const char *, int, const char *format, ...) {
  char buf[512];
  va_list args;
  va_start(args, format);
  vsnprintf(buf, sizeof(buf), format, args);
  va_end(args);
  logs += std::string(buf) + "\n";
}
void esp_log_str_(int, const char *, int, const char *text) { logs += std::string(text) + "\n"; }
}  // namespace esphome

// ---- the node under test

struct TestLock : sesame::SesameLock {
  using SesameLock::write_to_tx;
};

static ble_client::BLEClient client;
static TestLock lock_;
static sensor::Sensor pct, voltage, uptime, reconnects;
static binary_sensor::BinarySensor critical, connection;

static void event(esp_gattc_cb_event_t type, esp_ble_gattc_cb_param_t &param) {
  client.gattc_event_handler(type, IF, &param);
}

static void close_event() {
  esp_ble_gattc_cb_param_t p{};
  p.close.conn_id = CONN;
  p.close.status = ESP_GATT_OK;
  event(ESP_GATTC_CLOSE_EVT, p);
}

static std::string automation;
static bool automation_fails;

static void automate(const char *sensor) {
  if (automation != sensor)
    return;
  automation.clear();
  fail_next["write"] = automation_fails;
  lock_.unlock();
}

static void init(const std::string &secret, const std::string &option) {
  using Model = libsesame3bt::Sesame::model_t;
  const bool sensors = option != "nosensors";
  const auto model = option == "pro" ? Model::sesame_5_pro : option == "standard" ? Model::sesame_5 : Model::sesame_5_us;
  client.set_address(0x112233445566ULL);
  client.set_auto_connect(true);
  client.register_ble_node(&lock_);
  lock_.set_secret(model, secret);
  lock_.add_on_state_callback([](lock::LockState state) {
    printf("lock %d\n", state);
    automate("lock");
  });
  if (sensors) {
    lock_.set_battery_pct(&pct);
    lock_.set_battery_voltage(&voltage);
    lock_.set_battery_critical(&critical);
    lock_.set_connection_sensor(&connection);
    pct.add_on_state_callback([](float v) {
      printf("pct %.0f\n", v);
      automate("pct");
    });
    voltage.add_on_state_callback([](float v) {
      printf("voltage %.2f\n", v);
      automate("voltage");
    });
    critical.add_full_state_callback([](optional<bool>, optional<bool> v) {
      printf("critical %s\n", v.has_value() ? (*v ? "1" : "0") : "none");
      automate("critical");
    });
    connection.add_full_state_callback([](optional<bool>, optional<bool> v) {
      printf("connection %s\n", v.has_value() ? (*v ? "1" : "0") : "none");
      automate("connection");
    });
  }
  lock_.setup();
  client.setup();
  client.loop();
  esp_ble_gattc_cb_param_t p{};
  p.reg.status = ESP_GATT_OK;
  p.reg.app_id = client.app_id;
  event(ESP_GATTC_REG_EVT, p);
  if (lock_.is_failed())
    puts("failed");
}

int main() {
  setvbuf(stdout, nullptr, _IOFBF, 1 << 16);
  for (std::string line; std::getline(std::cin, line);) {
    std::istringstream in(line);
    std::string cmd, a, b;
    in >> cmd >> a >> b;
    esp_ble_gattc_cb_param_t p{};
    if (cmd == "init") {
      init(a, b);
    } else if (cmd == "tag") {
      lock_.set_history_tag(a);
    } else if (cmd == "table") {
      has_service = a.find('s') != std::string::npos;
      has_tx = a.find('t') != std::string::npos;
      has_rx = a.find('r') != std::string::npos;
      has_cccd = a.find('c') != std::string::npos;
    } else if (cmd == "fail") {
      fail_next[a] = 1;
    } else if (cmd == "automate") {  // automate <sensor> [ok]: unlock on its next update
      automation = a;
      automation_fails = b != "ok";
    } else if (cmd == "connect") {
      client.connect();
      p.connect.conn_id = CONN;
      memcpy(p.connect.remote_bda, client.get_remote_bda(), 6);
      event(ESP_GATTC_CONNECT_EVT, p);
      p = {};
      p.open.status = a == "bad" ? ESP_GATT_ERROR : ESP_GATT_OK;
      p.open.conn_id = CONN;
      memcpy(p.open.remote_bda, client.get_remote_bda(), 6);
      event(ESP_GATTC_OPEN_EVT, p);
    } else if (cmd == "discover") {
      cache_valid = true;
      if (has_service) {
        p.search_res.conn_id = CONN;
        p.search_res.start_handle = 0x0f;
        p.search_res.end_handle = 0x1f;
        p.search_res.srvc_id.uuid = uuid16(0xfd81);
        event(ESP_GATTC_SEARCH_RES_EVT, p);
        p = {};
      }
      p.search_cmpl.conn_id = CONN;
      p.search_cmpl.status = a == "bad" ? ESP_GATT_ERROR : ESP_GATT_OK;
      event(ESP_GATTC_SEARCH_CMPL_EVT, p);
    } else if (cmd == "registered") {
      p.reg_for_notify.status = a == "bad" ? ESP_GATT_ERROR : ESP_GATT_OK;
      p.reg_for_notify.handle = RX;
      event(ESP_GATTC_REG_FOR_NOTIFY_EVT, p);
    } else if (cmd == "written") {  // written <handle> <status>
      uint16_t handle = std::stoi(a, nullptr, 16);
      p.write.conn_id = CONN;
      p.write.handle = handle;
      p.write.status = static_cast<esp_gatt_status_t>(std::stoi(b, nullptr, 16));
      event(handle == CCCD ? ESP_GATTC_WRITE_DESCR_EVT : ESP_GATTC_WRITE_CHAR_EVT, p);
    } else if (cmd == "rx") {  // rx <hex> [handle]
      std::vector<uint8_t> data;
      for (size_t i = 0; i + 1 < a.size(); i += 2)
        data.push_back(std::stoi(a.substr(i, 2), nullptr, 16));
      p.notify.conn_id = CONN;
      p.notify.handle = b.empty() ? RX : std::stoi(b, nullptr, 16);
      p.notify.is_notify = true;
      p.notify.value = data.data();
      p.notify.value_len = data.size();
      event(ESP_GATTC_NOTIFY_EVT, p);
    } else if (cmd == "disconnected") {
      p.disconnect.reason = ESP_GATT_CONN_TIMEOUT;
      memcpy(p.disconnect.remote_bda, client.get_remote_bda(), 6);
      event(ESP_GATTC_DISCONNECT_EVT, p);
    } else if (cmd == "closed") {
      close_event();
    } else if (cmd == "advertise") {  // would the client connect to an advertisement?
      const uint8_t mac[6] = {0x66, 0x55, 0x44, 0x33, 0x22, 0x11};
      esp32_ble_tracker::ESPBTDevice device;
      device.from_scan_result(mac, -60, BLE_ADDR_TYPE_RANDOM, nullptr, 0);
      const bool found = client.parse_device(device);
      printf("found %d\n", found);
      if (found)
        client.set_state(esp32_ble_tracker::ClientState::IDLE);
    } else if (cmd == "history") {
      static text_sensor::TextSensor operation, source, tag;
      static sensor::Sensor timestamp;
      lock_.set_operation_time(&timestamp);
      timestamp.add_on_state_callback([](float v) { printf("time %.0f\n", v); });
      if (a != "time") {
        lock_.set_last_operation(&operation);
        lock_.set_operation_source(&source);
        lock_.set_operation_tag(&tag);
        operation.add_on_state_callback([](const std::string &v) { printf("operation %s\n", v.c_str()); });
        source.add_on_state_callback([](const std::string &v) { printf("source %s\n", v.c_str()); });
        tag.add_on_state_callback([](const std::string &v) { printf("tag %s\n", v.c_str()); });
      }
    } else if (cmd == "errors") {
      static text_sensor::TextSensor error;
      lock_.set_last_error(&error);
      error.add_on_state_callback([](const std::string &v) { printf("error %s\n", v.c_str()); });
    } else if (cmd == "mechanical") {
      static sensor::Sensor position, target;
      static binary_sensor::BinarySensor stopped, clutch;
      lock_.set_position(&position);
      lock_.set_target(&target);
      lock_.set_motor_stopped(&stopped);
      lock_.set_clutch_failed(&clutch);
      position.add_on_state_callback([](float v) { printf("position %.0f\n", v); });
      target.add_on_state_callback([](float v) { printf("target %.0f\n", v); });
      stopped.add_full_state_callback([](optional<bool>, optional<bool> v) {
        printf("stopped %s\n", v.has_value() ? (*v ? "1" : "0") : "none");
      });
      clutch.add_full_state_callback([](optional<bool>, optional<bool> v) {
        printf("clutch %s\n", v.has_value() ? (*v ? "1" : "0") : "none");
      });
    } else if (cmd == "diagnostics") {  // before init
      lock_.set_connection_uptime(&uptime);
      lock_.set_reconnect_count(&reconnects);
      uptime.add_on_state_callback([](float v) { printf("uptime %.0f\n", v); });
      reconnects.add_on_state_callback([](float v) { printf("reconnects %.0f\n", v); });
    } else if (cmd == "backoff") {
      lock_.set_reconnect_backoff(true);
    } else if (cmd == "auto_connect") {
      client.set_auto_connect(a == "1");
    } else if (cmd == "enable") {
      client.set_enabled(a == "1");
    } else if (cmd == "local_disconnect") {
      client.disconnect();
    } else if (cmd == "ble_disable") {
      client.ble_before_disabled_event_handler();
    } else if (cmd == "lock") {
      lock_.make_call().set_state(lock::LOCK_STATE_LOCKED).perform();
    } else if (cmd == "unlock") {
      lock_.unlock();
    } else if (cmd == "open") {
      lock_.open();
    } else if (cmd == "state") {
      lock_.make_call().set_state(static_cast<lock::LockState>(std::stoi(a))).perform();
    } else if (cmd == "advance") {
      now_ms += std::stoul(a);
      if (!client.is_idle())  // BLEClientBase disables its loop while idle
        client.loop();
      if (!lock_.is_failed())
        static_cast<Component &>(lock_).loop();
    } else if (cmd == "dump") {
      lock_.dump_config();
    } else if (cmd == "logs") {
      fputs(logs.c_str(), stdout);
    } else if (cmd == "query") {
      printf("node %d client %d state %d\n", (int) lock_.node_state, (int) client.state(), lock_.state);
    } else {
      puts("unknown command");
    }
    puts("rc 0");
    fflush(stdout);
  }
  client.release_services();  // a node never exits, so BLEClient has no destructor for these
}
