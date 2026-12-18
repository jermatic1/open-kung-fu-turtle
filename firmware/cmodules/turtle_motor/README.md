# turtle_motor

Closed-loop position control of the four H-bridge DC gear motors. A 1 kHz task on core 0 reads the pots (ADC1, 12-bit, 11 dB) and drives LEDC PWM (20 kHz, 10-bit) on the 8 motor pins. It claims ADC1 (no `machine.ADC` there).

## API
- `init()`, `deinit()` (coast all)
- `set(w0, w1, w2, w3)`: packed command words `(rot_power<<24)|(rot_timer<<16)|pv`; pv 9000 keep, 9001 coast, 9002 brake
- `set_target(ch, pv)`, `coast(ch)`, `brake(ch)`
- `feedback()` -> 4 raw pot counts
- `aux()` -> `(battery_raw, rail_raw, light_raw)` from GPIO3/4/6, sampled every 100 passes
- `get_state()` -> per channel `(target, feedback, level, mode, fault)`; mode 0 coast, 1 brake, 2 seek, 3 rotate; level is signed
- `faults()`, `clear_fault(ch)`
- `tune(deadband=, hysteresis=, gain=, max_level=, watchdog=, invert=, kp=, ki=, kff=, min_level=, ramp=)` returns the current values
- `trace(ch, ms)` captures `(fb, ramp_target, level)` every pass for up to 2000 ms; `trace_data()` returns them as little-endian int16 triples (`None` while capturing)

## Control law
Error = target - feedback. Within the deadband (35) the bridge brakes. Otherwise out = `kp`*err + `ki`*integral + `kff`*velocity (defaults 0.5, 0.002, 0.012) and level = `min_level` (8, just under where the leg starts to move) + |out|, times `gain` (1.0), capped at `max_level` (70). Measured: about 86 counts/s per level above the floor. Duty = level/74, clamped to 100 %; the PWM off-phase is brake. Error wraps at 3460 counts per turn, so a seek takes the short way round. Feedback outside 1..3549 means the pot wiper is in its gap (about 20 degrees per turn): the channel keeps driving the way it was going (or toward the nearer gap edge) at the level it had, at least 25, until feedback returns, and faults after 600 ms. Velocity is the target change between `set_target()` calls under 100 ms apart; with `ramp=1` (default) the target used for the error advances at that velocity between calls and the channel does not brake while it moves. Rotation mode counts `rot_timer` down every `ROT_TIMER_PERIOD_PASSES` (8) passes, then applies pv.

Safety: if no `set*` call arrives for `watchdog` seconds (2; 0 disables) all channels coast. Stall protection: level >= 50 for 400 ms with < 8 counts of pot movement coasts the channel and latches a fault (new commands ignored until `clear_fault(ch)` or `init()`). Level >= 90 for 2 s is capped at 40 until the error is within 2x deadband. Constants `STALL_*` are at the top of the C file. The board hook `boards/KUNG_FU_TURTLE/board_init.c` coasts GPIO11-18 at boot. Soft reset and `deinit()` also coast.

## Tune on hardware
`invert` (direction polarity per channel bit), `PWM_FREQ_HZ`, `LEVEL_FULL_SCALE` (74), `ROT_TIMER_PERIOD_PASSES`, gain, deadband.
