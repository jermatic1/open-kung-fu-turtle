// Shared PDM microphone capture on I2S0 (data GPIO40, clock GPIO41), 16-bit mono PCM.
// One owner at a time: the channel is not opened twice.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

typedef enum { MIC_OWNER_PYTHON = 1, MIC_OWNER_VOICE } mic_owner_t;

// Opens the mic for `owner`; ESP_ERR_INVALID_STATE if another owner holds it. The PDM clock is
// rate * 64 * (2 if dsr16 else 1): 2.048 MHz at 16 kHz with dsr16.
esp_err_t mic_capture_open(mic_owner_t owner, int rate, bool dsr16, bool clk_inv, bool right);
esp_err_t mic_capture_read(mic_owner_t owner, void *buf, size_t len, size_t *got, uint32_t timeout_ms);
void mic_capture_close(mic_owner_t owner);
