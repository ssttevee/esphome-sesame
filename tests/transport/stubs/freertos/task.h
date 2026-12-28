#pragma once
#include "FreeRTOS.h"
inline TaskHandle_t xTaskGetCurrentTaskHandle() { return nullptr; }
inline void vTaskDelay(TickType_t) {}
#define xTaskNotifyGiveIndexed(task, index) ((void) (task))
#define vTaskNotifyGiveIndexedFromISR(task, index, woken) ((void) (task))
#define ulTaskNotifyTakeIndexed(index, clear, ticks) ((void) (ticks))
