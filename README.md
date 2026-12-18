# Open Kung Fu Turtle

Open source firmware for the Kung Fu Turtle (KT2), a four-legged desk robot built on an
ESP32-S3. It replaces the factory software with MicroPython and adds a web interface for
controlling it from a phone or browser.

Once installed, the robot joins your Wi-Fi and serves its own control page. From there you can
drive it, run actions and stunts and watch its sensors live.

## Getting started

You need a Kung Fu Turtle, a USB cable, ESP-IDF 5.5 and Node.js. `firmware/README.md` walks
through building the image, flashing it the first time and updating it afterwards over USB or
Wi-Fi.

## Layout

| Directory | Contents |
|---|---|
| `firmware/` | MicroPython firmware: motor control, IMU, battery and power management, web server |
| `web/` | SvelteKit web interface, built into the firmware image |
| `docs/hardware.md` | What is known about the board: pins, motors, sensors and flash layout |

## License

MIT. The factory bootloader and its license record stay on the robot untouched; this project
never writes those flash regions.
