#pragma once
#include "esphome/core/component.h"
#include "esphome/core/string_ref.h"
namespace esphome {
/// Only what helpers.cpp and entity code name; never used by these tests.
struct Application {
  void feed_wdt() {}
};
inline Application App;
}  // namespace esphome
