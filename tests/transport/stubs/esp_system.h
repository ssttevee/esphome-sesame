#pragma once
#include <cstdlib>
#include "esp_err.h"
typedef enum { ESP_RST_UNKNOWN } esp_reset_reason_t;
[[noreturn]] inline void esp_system_abort(const char *) { abort(); }
