#define MICROPY_HW_BOARD_NAME               "Open Kung Fu Turtle firmware"
#define MICROPY_HW_MCU_NAME                 "ESP32-S3"

// Console is the chip's hardware USB-Serial/JTAG (enumerates without firmware
// help, so a hung app cannot lock out USB). No TinyUSB/OTG; GPIO43/44 stay free.
#define MICROPY_HW_ENABLE_USBDEV            (0)
#define MICROPY_HW_ESP_USB_SERIAL_JTAG      (1)
#define MICROPY_HW_ENABLE_UART_REPL         (0)

// No Bluetooth: nothing uses it, and its stack would take internal RAM Wi-Fi and voice need.
#define MICROPY_PY_BLUETOOTH                (0)

// IMU (ICM-40608) bus
#define MICROPY_HW_I2C0_SCL                 (5)
#define MICROPY_HW_I2C0_SDA                 (39)

// Motor pins to coast before anything else (boards/KUNG_FU_TURTLE/board_init.c).
void turtle_board_startup(void);
#define MICROPY_BOARD_STARTUP               turtle_board_startup
