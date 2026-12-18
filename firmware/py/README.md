# Python layer

The `robot` package on the `turtle_motor`, `turtle_imu` and `turtle_sys` C modules.

## Layout
- `robot/`: `_hw` (the only module that names the C modules), `legs`, `mover`, `gait`, `actions`,
  `motion`, `battery`, `power`, `adc`, `led`, `buzzer`, `_music`, `touch`, `light`, `_ticker`, and for the network `webapp`, `web`, `wifi`,
  `portal`, `udp`, `_dns`, `_page`, `log`, `record`.
- `boot.py` sets `sys.path` (`/my`, `.frozen`, `/lib`), injects `robot` into builtins and initialises the motor driver.
- `main.py` starts the battery watch and the web app, then rests the legs.
- `manifest.py` freezes `robot/`, `boot.py` and `main.py`, plus Microdot and the built web app.
- `tests/`: `python3 -I firmware/py/tests/test_firmware.py`.

## Design
One shared 20 ms `machine.Timer` (`robot/_ticker.py`) steps periodic players and runs only while one is registered, because blocking `sleep` would starve a uasyncio task. The buzzer queue is one of its players; each note is a counted RMT loop, so it stops by itself. Tunes are written in micro:bit `music` notation (`"c5:2 e5:2 g5:4"`, see `robot/_music.py`).

`robot/mover.py` is the only code that writes leg targets: a ticker job running one non-blocking
program at a time (keyframes, walk/drive with ramped per-side amplitudes and a dead-man
timeout, hold), coasting on any motor fault. `legs.hold` and `gait.walk` are blocking wrappers
over it. Every command names a `source`: `"app"` (scripts, REPL, the web app; the default) always
preempts, `"companion"` is the slot for autonomous behaviour and is refused while an app
program is busy or within `mover.QUIET_S` seconds of the last app command, and `"power"` is the
only source allowed while the battery watch has blocked movement. `mover.coast()` is the safety stop and is safe to call
from any thread.

`robot/actions.py` holds the named routines (sit, wave, kick, pee, ...): keyframe lists for
`mover.play`, or a function for anything else (`spin` walks), each with an optional start sound
and motor power level. Stunts (headstand, flip, somersault) run at full power and are listed
separately. `actions.play(name)` starts one without blocking, first playing the way back to
standing from wherever the robot is: a foot under the body swings over the top rather than
levering the body up, and a body upright on one end (IMU) is tipped onto its feet first.

`robot/power.py` watches the battery while the legs are still, warns once when it runs low,
parks and powers the robot off when it is empty, and provides `doze()`, the deep sleep that a
touch on the belly pad ends.

`robot/record.py` records sensors for tuning: `record.start(name, seconds)` samples the IMU,
touch pads and light sensor at 50 Hz on its own thread, starting the IMU if it is off. Rows stay
in RAM and are written to `/rec/<name>.csv` once the recording ends.
