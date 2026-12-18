"""Companion mode: the always-on behaviour loop that makes the robot a pet.

Every STEP_MS it reads the sensors, turns them into events (robot.sense), reacts to them and,
when nothing is happening, picks an idle behaviour by mood. Energy (0..1) drifts down over
time and with darkness and rises with interaction; mood() names it. Legs only move through
robot.mover with source="companion", so the app always wins; pick-up and flip coast the legs.
The touch pads are on the belly: touched while held it purrs (cradled), touched while on its
back it giggles and wiggles (tickle).
"""
import _thread
import math
import random
import sys
import time

from robot import power, settings
from robot.sense import THRESH, Sensors, linear

STEP_MS = 50
EVENT_LOG = 20
STACK = 12 * 1024
ERROR_PAUSE_MS = 1000
SOURCE = "companion"

ENERGY_START = 0.6
ENERGY_DECAY_PER_S = 1 / 1200
DARK_DECAY_PER_S = 1 / 90
BRIGHT_ENERGY = 0.5
WAKE_ENERGY = 0.3
DOZE_S = 600  # asleep and untouched this long on battery: power off (power.doze)
EVENT_ENERGY = {"pat": 0.08, "hold": 0.05, "both": 0.2, "bump": 0.1, "shake": 0.2,
                "putdown": 0.1, "upright": 0.05}
MOODS = ((0.15, "sleepy"), (0.4, "calm"), (0.65, "curious"), (0.85, "playful"), (2, "excited"))
IDLE_GAP_S = {"sleepy": (60, 120), "calm": (40, 90), "curious": (25, 60), "playful": (15, 40),
              "excited": (10, 25)}
# (moods, weight, behaviour)
IDLE = (
    (("calm", "curious"), 3, "look"),
    (("calm", "curious", "playful"), 2, "stretch"),
    (("sleepy", "calm", "curious", "playful"), 2, "fidget"),
    (("playful", "excited"), 3, "wiggle"),
    (("curious", "playful", "excited"), 2, "wander"),
    (("sleepy",), 6, "sleep"),
)

REST_AFTER_S = 120
MOVE_SETTLE_MS = 1000  # after the legs stop, the IMU is still shaken by the landing
REST_WINDOW_S = 600
REST_S = 60
FLAIL_MS = 1000
WANDER_DEG = 18
CRADLE_SOUND_GAP_S = 20
TICKLE_GAP_S = 2
TICKLE_ENERGY = 0.05

LED_COUNT = 10
LED_MAX = 60
COLORS = {"sleepy": 0x6020ff, "calm": 0x0060ff, "curious": 0x00ff60, "playful": 0xffa000,
          "excited": 0xff0080, "held": 0x0030ff, "low": 0xff0000, "flash": 0xffffff,
          "purr": 0xff6000}
BREATH_MS = {"sleepy": 6000, "calm": 4000, "curious": 3000, "playful": 2000, "excited": 1200}
SOUNDS = {"chirp": "e6:2 g6:2", "happy": "g5:2 c6:2 e6:2", "complain": "e5:4 d5:4 c5:8", "startle": "c6:2",
          "excited": "c6:2 e6:2 g6:2 c6:2", "yawn": "g5:4 e5:4 c5:4", "wake": "c5:2 e5:2 g5:4", "putdown": "g5:2 e5:2",
          "giggle": "g5:2 a5:2 c6:2 e6:2"}

STAND = [0, 0, 0, 0]
CROUCH = [25, 25, -25, -25]
LEAN = [15, 15, -15, -15]
LOOK = ([(0.6, [12, -12, 12, -12]), (0.8, [12, -12, 12, -12]), (0.6, [-12, 12, -12, 12]),
         (0.8, [-12, 12, -12, 12]), (0.6, STAND)])
SHAKE_OFF = [(0.12, [15, -15, 15, -15]), (0.12, [-15, 15, -15, 15])] * 3 + [(0.3, STAND)]
FLAIL = [(0.1, [40, -40, 40, -40]), (0.1, [-40, 40, -40, 40])] * (FLAIL_MS // 200)
STARTLE = [(0.15, CROUCH), (0.4, CROUCH), (0.4, STAND)]
SLOW_LEAN = [(1.2, LEAN), (1.5, LEAN), (1.0, STAND)]
TICKLE = [(0.1, [10, -10, 10, -10]), (0.1, [-10, 10, -10, 10])] * 3

TOUCH_EVENTS = ("pat", "hold", "both")
IMU_EVENTS = ("putdown", "flipped", "upright", "bump", "shake")
LIGHT_EVENTS = ("dark", "bright")
TOUCH_MASK_MS = 1500  # bump/shake this soon after a touch event is the touch itself
IMU_KEYS = ("ax", "ay", "az", "gx", "gy", "gz", "roll", "pitch", "ex", "ey", "ez", "dead")
DEBUG_THRESH = ("touch_z", "bump_g", "pick_acc_g", "pick_gyro_dps", "light_floor")


def _diff(a, b):
    return time.ticks_diff(a, b) if hasattr(time, "ticks_diff") else a - b


def _add(t, ms):
    return time.ticks_add(t, ms) if hasattr(time, "ticks_add") else t + ms


def _ticks():
    return time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)


def _scale(color, f):
    f = max(0.0, min(1.0, f)) * LED_MAX / 255
    return (int((color >> 16 & 255) * f) << 16 | int((color >> 8 & 255) * f) << 8
            | int((color & 255) * f))


def read_sensors():
    """One sample for robot.sense from the IMU, touch pads and light sensor."""
    from robot import _hw, adc, motion, touch

    s = motion.status()
    return {"ax": s["ax"], "ay": s["ay"], "az": s["az"], "ex": s["ex"], "ey": s["ey"],
            "ez": s["ez"], "dead": s["dead"], "gx": s["gx"], "gy": s["gy"], "gz": s["gz"],
            "roll": s["r"], "pitch": s["p"], "touch": touch.val(),
            "light": _hw.motor_aux()[adc.LIGHT]}


class Companion:
    """One instance drives the robot; every dependency can be injected for tests."""

    def __init__(self, read=None, mover=None, actions=None, led=None, buzzer=None,
                 power_state=None, doze=None, rand=None, on_sleep=None):
        if mover is None:
            from robot import mover
        if actions is None:
            from robot import actions
        if led is None:
            from robot import led
        if buzzer is None:
            from robot import buzzer
        self._read = read or read_sensors
        self._mover, self._actions, self._led, self._buzzer = mover, actions, led, buzzer
        self._power = power_state or power.state
        self._doze = doze or power.doze
        self._rand = rand or random.random
        self.on_sleep = on_sleep  # on_sleep(asleep) on each change, e.g. to pause voice
        self._slept = False
        self.sensors = Sensors()
        self.settings = settings.get()
        self.energy = ENERGY_START
        self.asleep = False
        self._asleep_at = None  # when the current sleep began
        self.low_battery = False  # power says low or empty: warning light, no idle play
        self.empty = False  # power parked the robot: sleep without reacting
        self.last_event = None
        self._last_event_ms = None
        self._last = None
        self._idle_at = None
        self._motion_s = 0.0
        self._settle_until = None
        self._rest_until = None
        self._app_has_legs = False
        self._later = []
        self._flash = None
        self._chirp_ms = None
        self._tickle_ms = None
        self._shown = None
        self.led_level = 0.0  # brightness 0..1 last shown, so sense can ignore its own light
        self._events = []  # last EVENT_LOG (now_ms, name), oldest first
        self.last_sample = None  # the sample read at the last step (time in _last)

    def reload_settings(self):
        self.settings = settings.get()
        if not self.settings["enabled"]:
            self.lights_off()

    def mood(self):
        for limit, name in MOODS:
            if self.energy < limit:
                return name
        return MOODS[-1][1]

    def resting(self, now):
        return self._rest_until is not None and _diff(self._rest_until, now) > 0

    def status(self, now=None):
        now = _ticks() if now is None else now
        ago = None if self._last_event_ms is None else _diff(now, self._last_event_ms)
        return {"mood": self.mood(), "energy": round(self.energy, 3),
                "picked_up": self.sensors.picked_up, "flipped": self.sensors.flipped,
                "last_event": self.last_event, "last_event_ms_ago": ago,
                "resting": self.resting(now), "low_battery": self.low_battery,
                "events": self.events(now),
                "settings": self.settings}

    def events(self, now):
        """[[ms_ago, name], ...], newest first."""
        return [[_diff(now, t), e] for t, e in reversed(self._events)]

    def step(self, now):
        dt = 0 if self._last is None else max(0, _diff(now, self._last)) / 1000
        self._last = now
        if self._idle_at is None:
            self._schedule_idle(now)
        busy = self._mover.busy()
        if busy:
            self._settle_until = _add(now, MOVE_SETTLE_MS)
        # the body still rocks after the legs stop: not a bump, not a pick-up
        self.sensors.walking = busy or (self._settle_until is not None
                                        and _diff(self._settle_until, now) > 0)
        s = self._read()
        s["led"] = self.led_level if self.settings["enabled"] else 0
        self.last_sample = s
        events = self.sensors.update(s, now)
        if not self.settings["enabled"]:
            return
        self._track_motion(busy, dt, now)
        self._check_battery()
        self._drift(dt)
        self._run_later(now)
        for e in events:
            self._event(e, now)
        if not events and not self.sensors.picked_up and not self.sensors.flipped:
            self._idle(now)
        self._lights(now)
        self._notify_sleep(self.asleep)
        self._maybe_doze(now)

    def _maybe_doze(self, now):
        if not self.asleep:
            self._asleep_at = None
            return
        if self._asleep_at is None:
            self._asleep_at = now
        quiet_since = self._asleep_at
        if self._last_event_ms is not None and _diff(self._last_event_ms, quiet_since) > 0:
            quiet_since = self._last_event_ms
        if self.empty or not self.settings["doze"] or _diff(now, quiet_since) < DOZE_S * 1000:
            return
        self.lights_off()
        self._doze()  # powers off; on USB it refuses and the robot stays asleep here
        self._asleep_at = now  # ask again in DOZE_S

    def stopped(self):
        """The loop has ended: lights off, and whoever follows our sleep is woken."""
        self.lights_off()
        self._notify_sleep(False)

    def _notify_sleep(self, asleep):
        if asleep != self._slept:
            self._slept = asleep
            if self.on_sleep:
                self.on_sleep(asleep)

    # Motion, lights and sound helpers

    def _may_move(self):
        if self._app_has_legs:
            idle = self._mover.app_idle_s()
            if idle is not None and idle <= self._mover.QUIET_S:
                return False
            self._app_has_legs = False
        return True

    def _moved(self, ok):
        if not ok:
            self._app_has_legs = True
        return ok

    def _play(self, frames, then="hold"):
        return self._may_move() and self._moved(self._mover.play(frames, then, source=SOURCE))

    def _action(self, name):
        return self._may_move() and self._moved(self._actions.play(name, source=SOURCE))

    def _walk(self, left, right, seconds):
        return self._may_move() and self._moved(
            self._mover.walk(left, right, 1.0, seconds=seconds, source=SOURCE))

    def _sound(self, name):
        if self.settings["sounds"]:
            self._buzzer.music(SOUNDS[name])

    def _flash_for(self, color, ms, now, pulse_ms=0, top=1.0):
        self._flash = (color, _add(now, ms), pulse_ms, top)

    def lights_off(self):
        self.led_level = 0.0
        self._show([0] * LED_COUNT)

    def _show(self, colors):
        if colors != self._shown:
            self._shown = colors
            self._led.on(colors)

    def _lights(self, now):
        f = self._flash
        if f is not None and _diff(f[1], now) <= 0:
            f = self._flash = None
        if f is not None:
            color, level = f[0], f[3]
            if f[2]:
                level *= 0.4 + 0.6 * (0.5 + 0.5 * math.sin(2 * math.pi * now / f[2]))
        elif self.sensors.picked_up:
            color, level = COLORS["held"], 0.5
        else:
            mood = self.mood()
            color = COLORS["low" if self.low_battery else mood]
            period = BREATH_MS["sleepy" if self.asleep or self.low_battery else mood]
            top = 0.25 if self.asleep or mood == "sleepy" else 1.0
            level = top * (0.5 - 0.5 * math.cos(2 * math.pi * now / period))
        self.led_level = level
        self._show([_scale(color, level)] * LED_COUNT)

    # State tracking

    def _drift(self, dt):
        rate = ENERGY_DECAY_PER_S + (DARK_DECAY_PER_S if self.sensors.dark
                                     and self.settings["light"] else 0)
        self.energy = max(0.0, self.energy - rate * dt)
        if self.asleep and self.energy >= WAKE_ENERGY and not self.empty:
            self._wake()

    def _track_motion(self, busy, dt, now):
        if busy:
            self._motion_s += dt
        self._motion_s = max(0.0, self._motion_s - dt * REST_AFTER_S / REST_WINDOW_S)
        if self._motion_s > REST_AFTER_S:
            self._motion_s, self._rest_until = 0.0, _add(now, REST_S * 1000)

    def _check_battery(self):
        state = self._power()
        self.low_battery = state != power.OK
        empty = state == power.EMPTY
        if empty and not self.empty:  # power has parked the legs: just doze off
            self.asleep = True
            self._later = []
        self.empty = empty

    def _schedule_idle(self, now):
        lo, hi = IDLE_GAP_S[self.mood()]
        self._idle_at = _add(now, int((lo + (hi - lo) * self._rand()) * 1000))

    def _run_later(self, now):
        due = [x for x in self._later if _diff(now, x[0]) >= 0]
        for x in due:
            self._later.remove(x)
            x[1]()

    # Reactions

    def _event(self, name, now):
        self.last_event, self._last_event_ms = name, now
        self._events.append((now, name))
        if len(self._events) > EVENT_LOG:
            self._events.pop(0)
        s = self.settings
        if name == "pickup":
            self._picked_up(now)
            return
        if name == "flipped":
            self._flipped(now)
            return
        if name in TOUCH_EVENTS and (self.sensors.picked_up or self.sensors.flipped):
            if s["touch"] and not self.empty:
                (self._cradle if self.sensors.picked_up else self._tickle)(now)
            return
        if self.sensors.picked_up and name not in ("putdown", "shake"):
            return
        if name in ("bump", "shake") and (self.sensors.touching() or any(
                e in TOUCH_EVENTS and _diff(now, t) < TOUCH_MASK_MS for t, e in self._events)):
            return
        if name in TOUCH_EVENTS and not s["touch"] or name in IMU_EVENTS and not s["imu"] \
                or name in LIGHT_EVENTS and not s["light"]:
            return
        self.energy = min(1.0, self.energy + EVENT_ENERGY.get(name, 0))
        self._schedule_idle(now)
        if name == "bright":
            self.energy = max(self.energy, BRIGHT_ENERGY)
        if self.empty:
            return
        if self.asleep:
            if name == "bright" or self.energy >= WAKE_ENERGY:
                self._wake()
            return
        react = getattr(self, "_on_" + name, None)
        if react:
            react(now)

    def _picked_up(self, now):
        self._mover.coast()
        self._later = []
        self.asleep = False
        if self.settings["imu"]:
            self._chirp(now)

    def _chirp(self, now):
        if self._chirp_ms is None or _diff(now, self._chirp_ms) >= CRADLE_SOUND_GAP_S * 1000:
            self._chirp_ms = now
            self._sound("chirp")

    def _cradle(self, now):
        self._flash_for(COLORS["held"], 6000, now, 3000, 0.5)
        self._chirp(now)

    def _tickle(self, now):
        if self._tickle_ms is not None and _diff(now, self._tickle_ms) < TICKLE_GAP_S * 1000:
            return
        self._tickle_ms = now
        self.energy = min(1.0, self.energy + TICKLE_ENERGY)
        self._play(TICKLE, "coast")
        self._flash_for(COLORS["flash"], 300, now)
        self._sound("giggle")

    def _flipped(self, now):
        if self.sensors.picked_up or not self.settings["imu"] or self.empty:
            self._mover.coast()
            return
        self._flail(now)

    def _flail(self, now):
        self._play(FLAIL, "coast")
        self._flash_for(COLORS["low"], FLAIL_MS, now, 300)
        self._later.append((_add(now, FLAIL_MS), self._complain))

    def _complain(self):
        if self.sensors.flipped:
            self._mover.coast()
            self._sound("complain")

    def _on_putdown(self, now):
        if self.sensors.flipped:
            self._flail(now)
            return
        self._play(SHAKE_OFF)
        self._sound("putdown")

    def _on_upright(self, now):
        self._action("stand")

    def _on_bump(self, now):
        self._play(STARTLE)
        self._flash_for(COLORS["flash"], 300, now)
        self._sound("startle")

    def _on_shake(self, now):
        if not self.sensors.picked_up:
            self._play(STARTLE)
        self._flash_for(COLORS["flash"], 300, now)
        self._sound("startle")

    def _on_pat(self, now):
        self._action("wiggle")
        self._sound("happy")

    def _on_hold(self, now):
        self._play(SLOW_LEAN)
        self._flash_for(COLORS["purr"], 3000, now, 800)

    def _on_both(self, now):
        self._action("dance")
        self._flash_for(COLORS["excited"], 3000, now, 300)
        self._sound("excited")

    # Idle behaviours

    def _idle(self, now):
        if _diff(now, self._idle_at) < 0:
            return
        self._schedule_idle(now)
        if self.asleep or self.low_battery or self.resting(now) or not self.settings["idle_motion"]:
            return
        if self._mover.busy():
            return
        mood = self.mood()
        options = [(w, b) for moods, w, b in IDLE
                   if mood in moods and (b != "wander" or self.settings["walking"])]
        if not options:
            return
        pick = self._rand() * sum(w for w, _ in options)
        for w, b in options:
            pick -= w
            if pick < 0:
                break
        getattr(self, "_idle_" + b)()

    def _idle_look(self):
        self._play(LOOK)

    def _idle_stretch(self):
        self._action("stretch")

    def _idle_fidget(self):
        leg = int(self._rand() * 4) % 4
        twitch = list(STAND)
        twitch[leg] = 10
        self._play([(0.4, twitch), (0.5, STAND)])

    def _idle_wiggle(self):
        self._action("wiggle")

    def _idle_wander(self):
        turn = (self._rand() - 0.5) * WANDER_DEG
        self._walk(WANDER_DEG + turn, WANDER_DEG - turn, 2 + self._rand())

    def _idle_sleep(self):
        self._fall_asleep()

    def _fall_asleep(self):
        self.asleep = True
        self._action("sleep")
        self._sound("yawn")

    def _wake(self):
        self.asleep = False
        if self.settings["idle_motion"] and not self.low_battery:
            self._action("stretch")
        self._sound("wake")


_companion = None
_state = {"running": False, "gen": 0}


def _voice_pause(asleep):
    from robot import voice

    voice.pause(asleep)


def _get():
    global _companion
    if _companion is None:
        _companion = Companion(on_sleep=_voice_pause)
    return _companion


def _run(c, gen):
    while _state["running"] and _state["gen"] == gen:
        t0 = _ticks()
        pause = STEP_MS
        try:
            c.step(t0)
        except Exception as e:
            print("companion:", repr(e))
            if hasattr(sys, "print_exception"):
                sys.print_exception(e)
            pause = ERROR_PAUSE_MS
        wait = pause - _diff(_ticks(), t0)
        if wait > 0:
            time.sleep(wait / 1000)
    c.stopped()


def start():
    """Start the IMU and the behaviour loop thread; False if it is already running."""
    from robot import motion

    if _state["running"]:
        return False
    if not motion.running():
        motion.start_rpy()
    c = _get()
    _state["running"] = True
    _state["gen"] += 1
    try:
        _thread.stack_size(STACK)
        _thread.start_new_thread(_run, (c, _state["gen"]))
    except Exception:
        _state["running"] = False
        raise
    return True


def stop():
    """Stop the loop within one step; it turns the lights off. The legs are left as they are."""
    _state["running"] = False


def status():
    d = _get().status()
    d["running"] = _state["running"]
    return d


def led_level():
    """The running companion's LED brightness 0..1; 0 when it is not running."""
    return _companion.led_level if _state["running"] and _companion is not None else 0.0


def _sensor_report(sn, s, t, events):
    d = sn.debug(s, t)
    imu = {k: s[k] for k in IMU_KEYS}
    imu["lin"] = linear(s)
    d.update(t_ms=t, imu=imu, events=events,
             thresh={k: THRESH[k] for k in DEBUG_THRESH})
    return d


_fallback = None


def sensors():
    """The latest sensor sample and what the detectors make of it (GET /api/sensors).

    Uses the running companion's last step; otherwise reads the sensors now and feeds a
    standalone Sensors, so touch baselines keep learning while the companion is off."""
    global _fallback
    c = _companion
    now = _ticks()
    if _state["running"] and c is not None and c.last_sample is not None:
        return _sensor_report(c.sensors, c.last_sample, c._last, c.events(now))
    if _fallback is None:
        _fallback = Sensors()
    from robot import mover

    _fallback.walking = mover.busy()
    s = read_sensors()
    s["led"] = 0.0
    _fallback.update(s, now)
    return _sensor_report(_fallback, s, now, [] if c is None else c.events(now))


def reload_settings():
    _get().reload_settings()
