# Open Kung Fu Turtle

Open source firmware for the Kung Fu Turtle (KT2), a four-legged desk robot built on an
ESP32-S3. It replaces the factory software with MicroPython that drives the legs from their position
feedback, keeps an eye on the battery and sleeps to save it.

## Getting started

You need a Kung Fu Turtle, a USB cable and ESP-IDF 5.5. `firmware/README.md` walks
through building the image, flashing it the first time and updating it afterwards over USB.

## Layout

| Directory | Contents |
|---|---|
| `firmware/` | MicroPython firmware: motor control, IMU, battery and power management |
| `docs/hardware.md` | What is known about the board: pins, motors, sensors and flash layout |

## License

MIT. The factory bootloader and its license record stay on the robot untouched; this project
never writes those flash regions.
