// Early board startup: drive the motor H-bridge inputs (GPIO 11-18) and the
// speaker I2S pins (GPIO 0, 42, 45; no amplifier enable pin is known) low
// before anything else runs, so nothing floats after reset.

#include "driver/gpio.h"

void boardctrl_startup(void);

void turtle_board_startup(void) {
    static const int low_pins[] = {11, 12, 13, 14, 15, 16, 17, 18, 0, 42, 45};
    for (size_t i = 0; i < sizeof(low_pins) / sizeof(low_pins[0]); i++) {
        int pin = low_pins[i];
        gpio_config_t cfg = {
            .pin_bit_mask = 1ULL << pin,
            .mode = GPIO_MODE_OUTPUT,
        };
        gpio_set_level(pin, 0);
        gpio_config(&cfg);
        gpio_set_level(pin, 0);
    }
    boardctrl_startup();
}
