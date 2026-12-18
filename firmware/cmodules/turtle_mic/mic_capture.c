#include "mic_capture.h"
#include "driver/i2s_pdm.h"
#include "freertos/FreeRTOS.h"

#define MIC_CLK GPIO_NUM_41
#define MIC_DIN GPIO_NUM_40

static i2s_chan_handle_t rx;
static mic_owner_t rx_owner;

esp_err_t mic_capture_open(mic_owner_t owner, int rate, bool dsr16, bool clk_inv, bool right) {
    if (rx != NULL && rx_owner != owner) {
        return ESP_ERR_INVALID_STATE;
    }
    mic_capture_close(owner);

    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chan_cfg.dma_desc_num = 8;
    chan_cfg.dma_frame_num = 256;
    esp_err_t err = i2s_new_channel(&chan_cfg, NULL, &rx);
    if (err != ESP_OK) {
        rx = NULL;
        return err;
    }

    i2s_pdm_rx_config_t cfg = {
        .clk_cfg = I2S_PDM_RX_CLK_DEFAULT_CONFIG(rate),
        .slot_cfg = I2S_PDM_RX_SLOT_PCM_FMT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {
            .clk = MIC_CLK,
            .din = MIC_DIN,
            .invert_flags = { .clk_inv = clk_inv },
        },
    };
    cfg.clk_cfg.dn_sample_mode = dsr16 ? I2S_PDM_DSR_16S : I2S_PDM_DSR_8S;
    cfg.slot_cfg.slot_mask = right ? I2S_PDM_SLOT_RIGHT : I2S_PDM_SLOT_LEFT;

    err = i2s_channel_init_pdm_rx_mode(rx, &cfg);
    if (err == ESP_OK) {
        err = i2s_channel_enable(rx);
    }
    if (err != ESP_OK) {
        i2s_del_channel(rx);
        rx = NULL;
        return err;
    }
    rx_owner = owner;
    return ESP_OK;
}

esp_err_t mic_capture_read(mic_owner_t owner, void *buf, size_t len, size_t *got, uint32_t timeout_ms) {
    if (rx == NULL || rx_owner != owner) {
        return ESP_ERR_INVALID_STATE;
    }
    return i2s_channel_read(rx, buf, len, got, pdMS_TO_TICKS(timeout_ms));
}

void mic_capture_close(mic_owner_t owner) {
    if (rx != NULL && rx_owner == owner) {
        i2s_channel_disable(rx);
        i2s_del_channel(rx);
        rx = NULL;
    }
}
