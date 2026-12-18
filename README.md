# Open Kung Fu Turtle

Open source firmware for the Kung Fu Turtle (KT2), a four-legged desk robot built on an
ESP32-S3. It replaces the factory software with MicroPython and adds a web interface, a
companion mode with moods and reactions, and offline voice commands.

Once installed, the robot joins your Wi-Fi and serves its own control page. From there you can
drive it, run actions and stunts, tune how the companion behaves, and watch its sensors live.
Say "Hey Nova" and it listens for commands like "stand up" or "do a flip" without any cloud
service.

## Getting started

You need a Kung Fu Turtle, a USB cable, ESP-IDF 5.5 and Node.js. `firmware/README.md` walks
through building the image, flashing it the first time and updating it afterwards over USB or
Wi-Fi.

## Layout

| Directory | Contents |
|---|---|
| `firmware/` | MicroPython firmware: motor control, IMU, battery and power management, web server, companion mode and speech recognition |
| `web/` | SvelteKit web interface, built into the firmware image |
| `apps/android/` | Android app that finds the robot on the network and opens its web interface |
| `docs/hardware.md` | What is known about the board: pins, motors, sensors and flash layout |

## License

MIT. The factory bootloader and its license record stay on the robot untouched; this project
never writes those flash regions.
