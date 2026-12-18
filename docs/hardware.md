# Hardware

What the firmware knows about the robot, determined by examining the board and its factory
firmware. Nothing here depends on that firmware's code.

## Board

- ESP32-S3 with 16 MB flash (DIO, 80 MHz) and 8 MB octal PSRAM; the console is the chip's
  native USB-Serial/JTAG port.
- The factory bootloader (ESP-IDF 4.4) stays in place and expects that flash configuration in the
  app image header. It does not support OTA rollback.
- The `nvs` partition at 0x9000 holds the factory firmware's license record. Our firmware never
  reads it, but restoring the factory firmware from a flash backup needs it, so nothing in this
  project writes that region.
- Flash layout used by this firmware (`firmware/boards/KUNG_FU_TURTLE/partitions-turtle.csv`):
  two 4 MB app slots, a 4 MB `model` partition for speech models and a 3.8 MB littlefs `sys`
  partition for the root filesystem.

## Pin map

| GPIO | Function |
|---|---|
| 0, 42, 45 | speaker, I2S: bit clock, word select, data |
| 1, 2 | touch pads (ESP32-S3 touch channels 1 and 2), under the belly |
| 3 | battery sense, ADC1 channel 2 |
| 4 | 2.8 V rail sense, ADC1 channel 3 |
| 5, 39 | IMU I2C: SCL, SDA |
| 6 | light sensor, ADC1 channel 5 |
| 7, 8, 9, 10 | leg position pots, ADC1 channels 6, 7, 8, 9 |
| 11-18 | motor H-bridge inputs, two per leg (see below) |
| 21 | passive buzzer |
| 38 | USB power present, active low, with pull-up |
| 40, 41 | PDM microphone: data, clock |
| 47 | WS2812 LED strip data, 10 pixels, GRB order |

## Legs

The four legs are DC gear motors with a potentiometer on the output shaft, not hobby servos.
Each has an H-bridge with two inputs: one high and the other low spins the motor, both high
brakes, both low coasts. Channels in `legs.ORDER` (front left, front right, rear left, rear
right): inputs GPIO 11/12 with pot GPIO 9, 17/18 with GPIO 8, 15/16 with GPIO 7, 13/14 with
GPIO 10. The pot reads about 50 to 3500 counts (12-bit) over a full turn, about 19 counts per
degree, and reads out of range in a gap of roughly 20 degrees where the wiper leaves the track.
The legs turn freely through 360 degrees. `turtle_motor` runs the position loop; its README
has the control details.

Because the motor driver uses all eight LEDC PWM channels, the buzzer is driven by RMT.

## IMU

TDK ICM-40608 (ICM-426xx register family) at I2C address 0x69, WHO_AM_I 0x39, on I2C port 0
at up to 800 kHz with the chip's internal pull-ups. Mounted upside down: resting upright, the
chip's +Z axis points at the floor, so the driver rotates readings 180 degrees about Y to get
az = +1 g when the robot stands. `turtle_imu` samples the FIFO at 1 kHz and runs the x-io
Fusion AHRS (NWU, no magnetometer, so yaw drifts).

## Power

- Battery voltage reaches ADC1 channel 2 through a divider; `robot/adc.py` holds the measured
  raw-to-millivolt table at 0 dB attenuation (3.0 V to 4.4 V in 100 mV steps) and
  `battery.calibrate(mv)` stores a per-robot correction.
- GPIO 38 reads low while USB power is present. It is not an RTC pin, so it cannot wake the chip
  from deep sleep; only the timer and touch pad 2 can.
- No software power-off path exists in hardware beyond deep sleep; the power switch cuts the
  pack.

## Other peripherals

- Light sensor: an analog photosensor on ADC1 channel 5, raw counts only.
- Touch pads: capacitive, read as raw counts (about 20000 and 31000 at rest); a finger raises a
  pad by roughly 3 %.
- Microphone: PDM, read over I2S0.
- Speaker: a small amplifier on I2S1. Its inputs must be held quiet in deep sleep or it hisses.
- LEDs: ten WS2812 pixels in a strip on GPIO 47.
