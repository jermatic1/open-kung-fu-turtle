"""Event detectors for the companion, fed one sensor sample at a time (no hardware access).

Sensors.update(sample, now_ms) takes a dict with ax, ay, az (g, status frame: az = +1 upright),
ex, ey, ez (linear acceleration in g, gravity removed), dead (the reconstructed accel axis
'x'/'y'/'z' or None), gx, gy, gz (deg/s), roll, pitch (deg), touch (two raw counts), light
(raw) and optionally led (the robot's own LED brightness 0..1, default 0) and returns the events of this step: pickup, putdown, flipped, upright, bump, shake, dark,
bright, pat, hold, both. Set `walking` while the legs move: it suppresses pick-up and raises the
bump threshold. The touch pads are on the belly, so a pad pressed while the gyro turns confirms a
pick-up and blocks put-down. Light readings taken while the LEDs are brighter than light_led_max are
ignored, since the sensor sees the robot's own LEDs. Thresholds are in THRESH so they can be tuned from record.py recordings.

The IMU detectors use linear acceleration over the live axes only: a dead axis is rebuilt from
the other two so that |a| is always 1 g, and its value carries no motion information.
"""
import math
import time

THRESH = {
    "imu_warmup_ms": 2000,  # restarted when the dead accel axis latches or unlatches
    "moving_grace_ms": 1500,  # pick-up and bump stay suppressed this long after the legs stop
    "pick_gyro_dps": 30,
    "pick_acc_g": 0.1,
    "pick_ms": 700,  # sliding window for the pick-up conditions below
    "pick_acc_ms": 250,  # time with lin > pick_acc_g in the window (a pat is shorter)
    "pick_tilt_deg": 8,  # roll or pitch change across the window (0: no tilt needed)
    "settle_acc_g": 0.08,
    "settle_gyro_dps": 10,
    "settle_az_g": 0.9,  # level (or upside down) when set down
    "settle_ms": 800,  # after an impact
    "settle_quiet_ms": 3000,  # without an impact (a still hand looks like the floor)
    "impact_g": 0.12,
    "flip_az_g": -0.5,
    "upright_az_g": 0.5,
    "flip_ms": 400,
    "bump_g": 0.3,
    "bump_moving_g": 1.5,
    "spike_gap_ms": 150,
    "shake_ms": 1500,
    "shake_count": 3,
    "light_sign": 1,  # +1: raw rises with light
    "light_alpha": 0.002,
    "light_drop": 0.4,
    "light_rise": 0.5,
    "light_min": 15,  # and the smoothed reading must move at least this many raw counts
    "light_ms": 1000,
    "light_floor": 20,  # no light events until the reference has exceeded this raw value
    "light_led_max": 0.05,  # light is only read while the LED level is at most this
    "light_smooth": 0.2,  # EMA weight of a new light reading
    "touch_sign": 1,  # +1: counts rise when touched (ESP32-S3)
    "touch_alpha": 0.02,
    "touch_warmup": 20,
    "touch_min_frac": 0.001,  # floor for the noise SD, as a fraction of the baseline
    "touch_z": 6.0,  # |z|: through the shell only pad 2 responds strongly; pad 1 sits near its SD floor
    "touch_z_off": 3.0,
    "touch_min_ms": 60,
    "hold_ms": 600,
    "touch_stuck_ms": 15000,  # re-baseline a pad that reads touched this long
}


def linear(s):
    """Magnitude of the linear acceleration (g) over the live accel axes of sample s."""
    dead = s["dead"]
    return math.sqrt(sum(s["e" + k] ** 2 for k in "xyz" if k != dead))


def _angle(d):
    """d (deg) wrapped to -180..180."""
    return (d + 180) % 360 - 180


def _diff(a, b):
    return time.ticks_diff(a, b) if hasattr(time, "ticks_diff") else a - b


class _Pad:
    """Running baseline of one touch pad over untouched samples, plus press state."""

    def __init__(self):
        self.n, self.mean, self.var = 0, 0.0, 0.0
        self.on, self.t0, self.used = False, None, False

    def z(self, x):
        sd = max(math.sqrt(self.var), abs(self.mean) * THRESH["touch_min_frac"], 1e-6)
        return THRESH["touch_sign"] * (x - self.mean) / sd

    def learn(self, x):
        self.n += 1
        a = max(1 / self.n, THRESH["touch_alpha"])
        d = x - self.mean
        self.mean += a * d
        self.var = (1 - a) * (self.var + a * d * d)

    def update(self, x, now):
        """Returns "press", "release", or None."""
        if self.n < THRESH["touch_warmup"]:
            self.learn(x)
            return None
        z = self.z(x)
        if not self.on:
            if abs(z) > THRESH["touch_z"]:  # contact can also pull the count down
                self.on, self.t0, self.used = True, now, False
                return "press"
            self.learn(x)
            return None
        if abs(z) < THRESH["touch_z_off"]:
            self.on = False
            return "release"
        if _diff(now, self.t0) > THRESH["touch_stuck_ms"]:
            self.on, self.mean = False, float(x)
        return None


class Sensors:
    def __init__(self):
        self.walking = False
        self.picked_up = False
        self.flipped = False
        self.dark = False
        self._t0 = None
        self._dead = None
        self._moved_ms = None
        self._lift = []  # (t, ms with accel, saw gyro, roll, pitch) per sample within pick_ms
        self._settle = None
        self._impact_ms = None
        self._flip_since = None
        self._spikes = []
        self._spiking = False
        self._light_ref = None
        self._light_avg = None
        self._light_since = None
        self._light_seen = False
        self._pads = (_Pad(), _Pad())

    def update(self, s, now):
        ev = []
        if self._t0 is None or s["dead"] != self._dead:
            self._t0, self._dead = now, s["dead"]
        if self.walking:
            self._moved_ms = now
        if _diff(now, self._t0) >= THRESH["imu_warmup_ms"]:
            self._imu(s, now, ev)
        if s.get("led", 0) <= THRESH["light_led_max"]:
            self._light(s["light"], now, ev)
        self._touch(s["touch"], now, ev)
        return ev

    def debug(self, s, now):
        """Touch, light and flag readings of sample s against the current state, which it leaves alone."""
        touch = []
        for p, x in zip(self._pads, s["touch"]):
            ready = p.n >= THRESH["touch_warmup"]
            touch.append({"raw": x, "mean": p.mean if p.n else None,
                          "z": p.z(x) if ready else None, "on": p.on})
        led = s.get("led", 0)
        light = {"raw": s["light"], "led": led, "accepted": led <= THRESH["light_led_max"],
                 "smoothed": self._light_avg, "ref": self._light_ref, "dark": self.dark}
        warm = self._t0 is not None and _diff(now, self._t0) >= THRESH["imu_warmup_ms"]
        flags = {"picked_up": self.picked_up, "flipped": self.flipped, "walking": self.walking,
                 "moving": self.moving(now), "warm": warm}
        return {"touch": touch, "light": light, "flags": flags}

    def moving(self, now):
        return self.walking or (self._moved_ms is not None
                                and _diff(now, self._moved_ms) < THRESH["moving_grace_ms"])

    def _imu(self, s, now, ev):
        az, lin = s["az"], linear(s)
        gyro = math.sqrt(s["gx"] ** 2 + s["gy"] ** 2 + s["gz"] ** 2)
        moving = self.moving(now)
        self._flip(az, now, ev)
        self._spike(lin, moving, now, ev)
        if self.picked_up:
            self._putdown(lin, gyro, az, now, ev)
        else:
            self._pickup(s, lin, gyro, moving, now, ev)

    def _flip(self, az, now, ev):
        bad = az < THRESH["flip_az_g"] if not self.flipped else az > THRESH["upright_az_g"]
        if not bad:
            self._flip_since = None
        elif self._flip_since is None:
            self._flip_since = now
        elif _diff(now, self._flip_since) >= THRESH["flip_ms"]:
            self.flipped = not self.flipped
            self._flip_since = None
            ev.append("flipped" if self.flipped else "upright")

    def _spike(self, size, moving, now, ev):
        spike = size > THRESH["bump_moving_g" if moving else "bump_g"]
        rising = spike and not self._spiking
        self._spiking = spike
        if size > THRESH["impact_g"]:
            self._impact_ms = now
        if not rising or (self._spikes and _diff(now, self._spikes[-1]) < THRESH["spike_gap_ms"]):
            return
        self._spikes = [t for t in self._spikes if _diff(now, t) < THRESH["shake_ms"]]
        self._spikes.append(now)
        if len(self._spikes) == 1:
            ev.append("bump")
        elif len(self._spikes) >= THRESH["shake_count"]:
            ev.append("shake")
            self._spikes = []

    def _pickup(self, s, lin, gyro, moving, now, ev):
        """Pick-up: within pick_ms, gyro seen and either a belly pad pressed (a hand lifting from
        underneath) or accel held for pick_acc_ms with the body tilted."""
        win = self._lift
        while win and _diff(now, win[0][0]) >= THRESH["pick_ms"]:
            win.pop(0)
        if moving:
            win.clear()
            return
        dt = _diff(now, win[-1][0]) if win else 0
        win.append((now, dt if lin > THRESH["pick_acc_g"] else 0,
                    gyro > THRESH["pick_gyro_dps"], s["roll"], s["pitch"]))
        first = win[0]
        tilt = max(abs(_angle(s["roll"] - first[3])), abs(_angle(s["pitch"] - first[4])))
        lifted = (sum(w[1] for w in win) >= THRESH["pick_acc_ms"]
                  and tilt >= THRESH["pick_tilt_deg"])
        if any(w[2] for w in win) and (self.touching() or lifted):
            self.picked_up, self._settle = True, None
            win.clear()
            ev.append("pickup")

    def _putdown(self, lin, gyro, az, now, ev):
        still = (lin < THRESH["settle_acc_g"] and gyro < THRESH["settle_gyro_dps"]
                 and abs(az) > THRESH["settle_az_g"])
        if not still or self.touching():  # a hand on the belly pads is still holding it
            self._settle = None
            return
        if self._settle is None:
            self._settle = now
        impact = self._impact_ms is not None and _diff(self._settle, self._impact_ms) < THRESH["settle_ms"]
        need = THRESH["settle_ms" if impact else "settle_quiet_ms"]
        if _diff(now, self._settle) >= need:
            self.picked_up, self._settle = False, None
            ev.append("putdown")

    def _light(self, x, now, ev):
        if self._light_ref is None:
            self._light_ref = self._light_avg = float(x)
            return
        self._light_avg += THRESH["light_smooth"] * (x - self._light_avg)
        x = self._light_avg
        self._light_seen = self._light_seen or self._light_ref > THRESH["light_floor"]
        if not self._light_seen:
            self._light_ref += THRESH["light_alpha"] * (x - self._light_ref)
            return
        ref = max(self._light_ref, 1)
        change = THRESH["light_sign"] * (x - ref) / ref
        crossed = abs(x - ref) >= THRESH["light_min"] and (
            change > THRESH["light_rise"] if self.dark else -change > THRESH["light_drop"])
        if not crossed:
            self._light_since = None
            self._light_ref += THRESH["light_alpha"] * (x - self._light_ref)
        elif self._light_since is None:
            self._light_since = now
        elif _diff(now, self._light_since) >= THRESH["light_ms"]:
            self.dark = not self.dark
            self._light_ref, self._light_since = x, None
            ev.append("dark" if self.dark else "bright")

    def touching(self):
        """True while either pad reads pressed (before any pat/hold event is decided)."""
        return any(p.on for p in self._pads)

    def _touch(self, values, now, ev):
        pads = self._pads
        changes = [p.update(x, now) for p, x in zip(pads, values)]
        a, b = pads
        if a.on and b.on and not (a.used and b.used):
            a.used = b.used = True
            ev.append("both")
        for p, c in zip(pads, changes):
            if p.used:
                continue
            held = _diff(now, p.t0) if p.t0 is not None else 0
            if p.on and held >= THRESH["hold_ms"]:
                p.used = True
                ev.append("hold")
            elif c == "release" and THRESH["touch_min_ms"] <= held < THRESH["hold_ms"]:
                ev.append("pat")
