#pragma once
#include <cstdint>
inline uint32_t esp_rom_crc32_le(uint32_t, const uint8_t *, uint32_t) { return 0; }
inline uint16_t esp_rom_crc16_le(uint16_t, const uint8_t *, uint32_t) { return 0; }
inline uint16_t esp_rom_crc16_be(uint16_t, const uint8_t *, uint32_t) { return 0; }
