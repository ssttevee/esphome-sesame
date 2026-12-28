#pragma once
// Host replacement for the defines.h that ESPHome generates per build.
#include "esphome/core/macros.h"
#define USE_ESP32_BLE_CLIENT
#define USE_ESP32_BLE_DEVICE
#define USE_ESP32_BLE_UUID
#define USE_LOCK
#define USE_SENSOR
#define USE_BINARY_SENSOR
#define ESPHOME_THREAD_MULTI_ATOMICS
#define ESPHOME_LOOP_MAX_SLEEP_MS 2000
#define ESPHOME_WDT_FEED_INTERVAL_MS 1000
#define ESPHOME_COMPONENT_COUNT 4
