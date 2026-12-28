#pragma once

#include "esphome/core/defines.h"

#ifdef USE_ESP32

#include "esphome/components/binary_sensor/binary_sensor.h"
#include "esphome/components/ble_client/ble_client.h"
#include "esphome/components/lock/lock.h"
#include "esphome/components/sensor/sensor.h"
#include "esphome/components/text_sensor/text_sensor.h"
#include "esphome/core/component.h"
#include "sesame_core.h"

#include <string>

namespace esphome::sesame {

/// Sesame 5 series lock on ESPHome's native BLE client.
class SesameLock : public lock::Lock,
                   public Component,
                   public ble_client::BLEClientNode,
                   public libsesame3bt::core::SesameBLEBackend {
 public:
  SesameLock();

  void set_secret(libsesame3bt::Sesame::model_t model, const std::string &hex);
  void set_history_tag(const std::string &tag) { this->history_tag_ = tag; }
  void set_last_operation(text_sensor::TextSensor *sensor) { this->last_operation_ = sensor; }
  void set_operation_source(text_sensor::TextSensor *sensor) { this->operation_source_ = sensor; }
  void set_operation_tag(text_sensor::TextSensor *sensor) { this->operation_tag_ = sensor; }
  void set_operation_time(sensor::Sensor *sensor) { this->operation_time_ = sensor; }
  void set_last_error(text_sensor::TextSensor *sensor) { this->last_error_ = sensor; }
  void set_position(sensor::Sensor *sensor) { this->position_ = sensor; }
  void set_target(sensor::Sensor *sensor) { this->target_ = sensor; }
  void set_motor_stopped(binary_sensor::BinarySensor *sensor) { this->motor_stopped_ = sensor; }
  void set_clutch_failed(binary_sensor::BinarySensor *sensor) { this->clutch_failed_ = sensor; }
  void set_battery_pct(sensor::Sensor *sensor) { this->battery_pct_ = sensor; }
  void set_battery_voltage(sensor::Sensor *sensor) { this->battery_voltage_ = sensor; }
  void set_battery_critical(binary_sensor::BinarySensor *sensor) { this->battery_critical_ = sensor; }
  void set_connection_sensor(binary_sensor::BinarySensor *sensor) { this->connection_sensor_ = sensor; }
  /// Seconds since the login, unknown while disconnected.
  void set_connection_uptime(sensor::Sensor *sensor) { this->connection_uptime_ = sensor; }
  /// Logins since boot, not counting the first.
  void set_reconnect_count(sensor::Sensor *sensor) { this->reconnect_count_ = sensor; }
  /// Pause automatic reconnects after repeated failures. Only for a client with auto_connect on: that setting
  /// cannot be read back, and the end of a pause turns it on.
  void set_reconnect_backoff(bool enabled) { this->backoff_enabled_ = enabled; }

  void setup() override;
  /// Overrides both Component::loop() and BLEClientNode::loop(), so it runs up to twice per main loop pass.
  void loop() override;
  void dump_config() override;
  void gattc_event_handler(esp_gattc_cb_event_t event, esp_gatt_if_t gattc_if,
                           esp_ble_gattc_cb_param_t *param) override;
  bool write_to_tx(const uint8_t *data, size_t size) override;

 protected:
  void control(const lock::LockCall &call) override;

  void subscribe_();
  void on_notify_(const uint8_t *data, uint16_t size);
  void on_core_state_(libsesame3bt::core::state_t state);
  void on_status_(const libsesame3bt::core::Status &status);
  void on_history_(const libsesame3bt::core::History &history);
  /// Count a session that ended without a status, and pause reconnects after several in a row.
  void count_failure_();
  void end_backoff_();
  /// Forget the session and live readings, retaining historical diagnostics.
  void reset_();
  /// Forget the session and drop the link. Never call it from a core callback.
  void fail_(const char *reason);

  libsesame3bt::core::SesameClientCore core_;
  std::string history_tag_{"ESPHome"};
  text_sensor::TextSensor *last_operation_{nullptr};
  text_sensor::TextSensor *operation_source_{nullptr};
  text_sensor::TextSensor *operation_tag_{nullptr};
  sensor::Sensor *operation_time_{nullptr};
  time_t last_history_time_{0};
  int32_t last_history_id_{0};
  uint32_t history_changed_{0};
  size_t message_bytes_{0};
  bool history_enabled_{false};
  bool history_due_{false};
  bool history_waiting_{false};
  text_sensor::TextSensor *last_error_{nullptr};
  sensor::Sensor *position_{nullptr};
  sensor::Sensor *target_{nullptr};
  binary_sensor::BinarySensor *motor_stopped_{nullptr};
  binary_sensor::BinarySensor *clutch_failed_{nullptr};
  sensor::Sensor *battery_pct_{nullptr};
  sensor::Sensor *battery_voltage_{nullptr};
  sensor::Sensor *connection_uptime_{nullptr};
  sensor::Sensor *reconnect_count_{nullptr};
  binary_sensor::BinarySensor *battery_critical_{nullptr};
  binary_sensor::BinarySensor *connection_sensor_{nullptr};
  uint32_t phase_started_{0};  // subscription, then login
  uint32_t command_started_{0};
  uint32_t uptime_updated_{0};
  uint32_t uptime_s_{0};
  uint32_t reconnects_{0};
  uint32_t backoff_started_{0};
  uint32_t backoff_ms_{0};  // 0: not paused
  uint16_t tx_handle_{0};
  uint16_t rx_handle_{0};
  uint16_t cccd_handle_{0};
  uint8_t failures_{0};
  bool attempt_open_{false};  // Includes service discovery, before notification handles are valid.
  bool linked_{false};
  bool had_session_{false};
  bool command_failed_{false};
  bool backoff_enabled_{false};
  lock::LockState reported_{lock::LOCK_STATE_NONE};  // by the lock in this session
  lock::LockState pending_{lock::LOCK_STATE_NONE};   // commanded, not reported yet
};

}  // namespace esphome::sesame

#endif  // USE_ESP32
