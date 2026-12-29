#pragma once
// The real header asserts 32-bit struct sizes. The BLE client only needs these.
#include <esp_gap_ble_api.h>
#include <esp_gattc_api.h>
#include <functional>
#include <span>
#include "esphome/components/esp32_ble/ble_scan_result.h"
#include "esphome/components/esp32_ble/ble_uuid.h"
#include "esphome/core/component.h"
namespace esphome::esp32_ble {
// ESP32BLETracker inherited these interfaces through 2026.3.
struct GAPEventHandler {
  virtual void gap_event_handler(esp_gap_ble_cb_event_t, esp_ble_gap_cb_param_t *) = 0;
};
struct GAPScanEventHandler {
  virtual void gap_scan_event_handler(const BLEScanResult &) = 0;
};
struct GATTcEventHandler {
  virtual void gattc_event_handler(esp_gattc_cb_event_t, esp_gatt_if_t, esp_ble_gattc_cb_param_t *) = 0;
};
struct BLEStatusEventHandler {
  virtual void ble_before_disabled_event_handler() = 0;
};
class ESP32BLE {
 public:
  bool is_active() { return true; }
  void get_mac_msb_first(uint8_t *) const {}
};
extern ESP32BLE *global_ble;
}  // namespace esphome::esp32_ble
