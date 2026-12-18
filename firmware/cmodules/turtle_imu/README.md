# turtle_imu

ICM-40608 (I2C0, SDA 39, SCL 5, 800 kHz, 0x69) driver plus x-io Fusion AHRS
(v1.2.9, fetched by CMake FetchContent).

## API
- `start()` / `stop()`: init chip and sampling task; power down.
- `status()`: dict `ax ay az` (g), `gx gy gz` (deg/s), `r p y` (deg), `ex ey ez` (g, gravity removed), `vx vy vz` (cm/s), `dx dy dz` (cm), `dead` (reconstructed axis name or `None`).
- `set_heading(deg)`, `reset()` (fusion, v, d), `rpy()`, `get_flag()` (initialising, angular-rate, acceleration, magnetic recovery), `temp()`.
- `accel()`, `gyro()`: chip-frame tuples. `values()`: `(ax, ay, az, gx, gy, gz, r, p)`, accel-only angles.
- `offset()`: hold still, averages 500 samples, returns `(accel, gyro)` offsets. `clear_offset()` zeroes them.
- `cal(offset=(ox,oy,oz), scale=(sx,sy,sz))`: per-axis accel calibration, `corrected = (raw - offset) / scale`, chip frame, applied before dead-axis reconstruction and fusion (and before `offset()`). Either argument may be omitted; returns `(offset, scale)`. Defaults `(0,0,0)`, `(1,1,1)`; not persisted (see `robot.motion.save_cal`). Scale must be 0.5 to 2.

- `dead_axis()`: the accelerometer axis currently reconstructed (`'x'`, `'y'`, `'z'`) or `None`. `dead_axis(None)` disables reconstruction, `dead_axis('x'|'y'|'z')` forces it, `dead_axis('auto')` restores detection (default).

## Dead accelerometer axis
This unit's accelerometer X is dead (stuck at raw -32766). Auto-detect latches an axis whose raw
value stays at |raw| >= 32700 for over 1 s while the other two read a 0.5 to 1.5 g vector; it
unlatches after 1 s without saturation. A dead axis is replaced before fusion by
`sign * sqrt(max(0, 1 - a1^2 - a2^2))`, the sign taken from the AHRS's gyro-integrated direction of
gravity (near level, from the previous accel vector turned by the gyro), so it follows tilts either
way through level, slow or fast. Above 1 g in the other axes it clamps to 0 and
Fusion's acceleration rejection takes over. `accel()`, `status()` ax and the fusion see the
reconstructed value. Limitation: real acceleration along that axis is unknown, so its `e`, `v`
and `d` are unreliable, and the reconstructed value is always a gravity component.

## Task model
One FreeRTOS task, core 1, priority 20, polls the FIFO every 4 ms and runs one
Fusion step per 16-byte packet (dt = 1 ms). Python reads a snapshot copied
under a spinlock; commands are applied by the task on the next packet.

## Conventions
Status frame is the chip rotated 180 degrees about Y: (x, y, z) -> (-x, y, -z),
per `docs/hardware.md`. Fusion runs NWU, gain 0.5, no magnetometer.
Physical mounting orientation is not yet known.
