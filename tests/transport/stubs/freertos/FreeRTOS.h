#pragma once
#include <cstddef>
#include <cstdint>
typedef void *SemaphoreHandle_t;
typedef void *TaskHandle_t;
typedef uint32_t TickType_t;
typedef int BaseType_t;
#define portTICK_PERIOD_MS 1
#define portMAX_DELAY 0xffffffffu
#define pdTRUE 1
#define pdMS_TO_TICKS(x) (x)
#define configTASK_NOTIFICATION_ARRAY_ENTRIES 2
#define vPortYield() ((void) 0)
inline int xPortInIsrContext() { return 0; }
