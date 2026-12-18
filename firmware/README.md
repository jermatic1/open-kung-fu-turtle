# Open Kung Fu Turtle firmware

MicroPython v1.29.0 (ESP-IDF 5.5) for the robot, built as an app image that runs under the
factory bootloader. The bootloader and nvs are never written; the partition table is ours
(`boards/KUNG_FU_TURTLE/partitions-turtle.csv`): two 4 MB app slots, a 4 MB `model`
partition for speech models and a 3.8 MB littlefs root (`sys`).

The REPL is on the chip's hardware USB-Serial/JTAG port, so USB enumerates even if the
firmware hangs. Boot starts the web app, companion mode and the IMU, then, if the robot is
level, still and not on the USB cable, stands it up, lies it down slowly and lets the legs go
limp (tilted, held, moving or plugged in, the legs are left as they are).

## Robot settings

Per-robot settings are in `/motor_cfg.json` on the robot and applied at boot (motor ones as in
`turtle_motor.tune()`). Calibrate the battery reading with `robot.battery.calibrate(mv)`.
The battery is watched while the legs are still: below 3.6 V the robot chirps once and the
companion stops playing on its own (`low`); below 3.45 V it lies down and powers off (`empty`),
waking for a moment every minute to look for a charger. Plugged into a computer it stays on but
refuses to move. `GET /api/status` `battery` shows the state. On battery, the companion also
powers off after ten minutes asleep and untouched (the `doze` toggle), as does `POST /api/sleep`
or the web app's "Power off now"; touching the belly pad wakes it (a full boot with a chirp), and
every 30 minutes it wakes briefly to check for a charger.
`robot.legs` moves the legs in degrees (0 is straight down, positive is forward), and
`robot.gait.walk(seconds)` walks.

## Wi-Fi and web app

With no home network saved, the robot runs an open hotspot `kung-fu-XXXX`. Joining it opens a
setup page (also at `http://192.168.4.1/setup`) for picking a home network. Once the robot is
on the home network the hotspot turns off; it comes back if that network is lost for 30 s.

- Find robots: send `kung-fu` to UDP port 47220 (broadcast, same subnet only); each replies
  with JSON `{"name", "ip", "version"}`.
- HTTP API on port 80, with no authentication: `GET /api/status`, `GET /api/log` (new console
  output), `GET /api/wifi/scan`, `POST /api/wifi/join` `{"ssid", "key"}`,
  `POST /api/wifi/forget`, `POST /api/wifi/hotspot` `{"ssid", "key"}`, `POST /api/run`
  (Python source as the body), `POST /api/stop`, `POST /api/sleep`. JSON bodies need
  `Content-Type: application/json`.
  - `POST /api/drive` `{"x", "y"}`: turn and speed, -1..1; resend within 0.8 s or the robot stops.
  - `GET /api/actions`: `[{"name", "label", "seconds"}]`; `POST /api/action` `{"name"}` starts one.
  - `GET /api/companion`: mood, state and toggles; `POST /api/companion` `{"sounds": false, ...}`
    changes toggles (`enabled`, `touch`, `imu`, `light`, `idle_motion`, `sounds`, `walking`, `voice`, `doze`).
  - `POST /api/sleep`: power off until the belly pad is touched; 409 on USB power.
  - `GET /api/sensors`: the latest raw IMU, touch and light readings with the detectors' state.
  - `POST /api/imu/calibrate`: with the robot on a flat surface, stores the accelerometer offset.
  - `GET /api/record`: saved sensor recordings; `POST /api/record` `{"name", "seconds"}` starts one.
  - `GET /api/record/status`: `{"running", "name", "elapsed_ms"}`.
  - `GET /api/record/<name>`: the CSV; `DELETE /api/record/<name>` deletes it.
  - `POST /api/mic` `{"seconds"?, "dsr"?, "clk_inv"?, "right"?}`: records up to 5 s from the mic and returns a 16 kHz WAV.

## Voice commands

Offline speech recognition (esp-sr) runs on the robot: say "Hey Nova" (it chirps and flashes the
LEDs), then a command: stand up, sit down, lie down, wave, shake hands, stretch, wiggle, dance,
spin, kick, headstand, play dead, go to sleep, do a flip, walk forward, walk backward, turn
left, turn right, stop. Commands act like the web app's buttons. It listens while the `voice`
setting is on (default), not while the buzzer plays, and not while the companion sleeps (to save
battery; touch or pick the robot up to wake it, or turn the companion off). The models are loaded at boot from the `model` partition, only
if a model has been installed (see Build); `GET /api/status` `voice` shows `listening`, `error`
(why it is off, e.g. "no model installed"), `last` and the recogniser counters. Turning `voice`
off in `POST /api/companion` also frees the microphone for `POST /api/mic`, which fails while
voice is listening.

## Web app

The robot's web app is in `../web` (SvelteKit). `make web` builds it and generates
`py/build/web_assets.py`; `make build` does this first when node is installed, and the
firmware serves it at `/`. For development, `ROBOT_HOST=<ip> npm run dev` in `web/` proxies
`/api` to the robot.

## Build

    source ~/esp/esp-idf/export.sh   # once per shell, if building by hand
    make build                       # build-KUNG_FU_TURTLE/micropython.bin
    make size                        # must fit the 4 MB slot

`make build` fetches Microdot into `deps/` (git-ignored) and builds from a copy of the
MicroPython esp32 port in `deps/mp`, so the pinned esp-sr component (fetched by the IDF
component manager, needs network) and its lockfile stay out of `~/esp/micropython`. It also
builds the speech model, `build-KUNG_FU_TURTLE/srmodels/srmodels.bin`.

`cmodules/micropython.cmake` is included automatically when present
(`make build MP_ARGS=` for a stock-modules-only build).

## Flash and switch

Flash targets print the esptool command; add `CONFIRM=1` to run it. `IMAGE=` selects the app
binary (default `build-KUNG_FU_TURTLE/micropython.bin`).

    make flash-table CONFIRM=1    # once: partition table, app into slot 1, boot slot 1,
                                  # blank root filesystem (restore settings files after)
    make flash-slot1 CONFIRM=1    # write app to slot 1 (0x30000); flash-slot2 = 0x430000
    make boot-slot1 CONFIRM=1     # otadata -> boot slot 1 (boot-slot2 likewise)
    make flash-model CONFIRM=1    # speech model + its commit record -> "model" partition
                                  # (MODEL=... overrides the built srmodels.bin)

Day to day, update over the normal USB port instead; it streams the image into the inactive
app slot, verifies a CRC32, selects that slot and resets (a few minutes, motors stay under
control):

    make install                  # print command
    make install CONFIRM=1        # IMAGE=... as above
    make install-model CONFIRM=1  # same for the speech model (MODEL=...); stops voice, resets
    make install-http CONFIRM=1 HOST=192.168.1.20   # the firmware image over Wi-Fi instead

Warning: while esptool holds the chip in download mode, and on any firmware that does not
initialise them, the eight H-bridge inputs (GPIO 11-18) float and the motors can be driven at
full power into their end stops. Flash with esptool only with the motors unplugged or the robot
held so a stall can be cut quickly, and prefer `make install` where possible.

Port defaults to `/dev/ttyACM0` (`PORT=...` to change).

## Safety

- Never erase flash or the nvs partition (0x9000): it holds the factory firmware's license
  record, which a factory restore needs (see `docs/hardware.md`).
- Do not use `erase-flash`; write only the regions above.
- The root filesystem (littlefs) lives on the "sys" partition (0xC30000) and is formatted on
  first boot if invalid. Settings files (`motor_cfg.json`, `imu_cal.json`, `wifi.json`,
  `companion.json`) live there; copy them off before anything that blanks it.
- The factory firmware and its partition layout are restored only from the full flash backup
  (`esptool write-flash 0x0 <backup>.bin`).
