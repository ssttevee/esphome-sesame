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
class ESP32BLE {
 public:
  bool is_active() { return true; }
  void get_mac_msb_first(uint8_t *) const {}
};
extern ESP32BLE *global_ble;
}  // namespace esphome::esp32_ble
