"""Battery watch: warns when the pack runs low and powers the robot off before it is empty.

A reading only counts after the legs have been still for SETTLE_MS (a working motor pulls the
voltage down) and the state only changes when CONFIRM readings in a row agree. "low" is a
warning: one soft sound, and the companion stops playing on its own. "empty" parks the robot
(lies it down when it is upright, otherwise just lets the legs go), refuses every move and then
powers off: a deep sleep that wakes every WAKE_MS to look for a charger. Plugged into a computer
it stays awake, parked. Charging lifts the block at once; "ok" comes back at CHARGED_MV.

doze() is the everyday power-off: on battery, the robot parks and deep sleeps until the belly
pad is touched; a timer wakes it every DOZE_WAKE_MS and, with no charger and no touch, it goes
straight back to sleep from start().
"""
import _thread
import time

from robot import _hw, battery, mover

OK, LOW, EMPTY = "ok", "low", "empty"
LOW_MV = 3600
EMPTY_MV = 3450
CHARGED_MV = 3800
EVERY_MS = 10000
SETTLE_MS = 2000
CONFIRM = 3
WAKE_MS = 60000
DOZE_WAKE_MS = 30 * 60000
PARK_MS = 3000
NOTE_DOZE = b"doze"
STEP_MS = 500
STACK = 8 * 1024
LOW_SOUND = "e5:4 c5:4"
REASON = "battery empty"


def _ticks():
    return time.ticks_ms()


def _diff(a, b):
    return time.ticks_diff(a, b)


def _park():
    from robot import actions

    actions.park()


def _sound():
    from robot import buzzer, settings

    if settings.get()["sounds"]:
        buzzer.music(LOW_SOUND)


def _power_off(wake_ms):
    print("battery empty: powering off until a charger is plugged in")
    _hw.power_off(wake_ms)


def can_doze():
    """Only on battery: a charger or a computer on the USB port keeps the robot awake."""
    return not battery.usb() and not _hw.usb_connected()


def doze():
    """Park the legs and power off until the belly pad is touched; False when on USB."""
    if not can_doze():
        return False
    print("dozing off: touch the belly to wake")
    _park()
    t0 = _ticks()
    while mover.busy() and _diff(_ticks(), t0) < PARK_MS:
        time.sleep_ms(50)
    _hw.sleep_note(NOTE_DOZE)
    _hw.power_off(DOZE_WAKE_MS, touch=True)
    return True


def _resume():
    """Sort out a deep-sleep wake before anything else runs: a doze that the timer ended goes
    straight back to sleep unless USB is attached. Returns (dozed, woke_by_touch)."""
    dozed = _hw.sleep_note() == NOTE_DOZE
    if not dozed:
        return False, False
    touched = _hw.wake_reason() == "touch"
    if not touched and can_doze():
        _hw.power_off(DOZE_WAKE_MS, touch=True)
    _hw.sleep_note(b"")
    return True, touched


class Watch:
    def __init__(self, read_mv=None, charging=None, usb=None, busy=None, park=None, sound=None,
                 power_off=None, woke=False):
        self._read_mv = read_mv or battery.val
        self._charging = charging or battery.usb
        self._usb = usb or _hw.usb_connected
        self._busy = busy or mover.busy
        self._park = park or _park
        self._sound = sound or _sound
        self._power_off = power_off or _power_off
        self._woke = woke  # from the empty-battery sleep: anything short of LOW_MV is still empty
        self.state = OK
        self.mv = None
        self.charging = False
        self._readings = []
        self._at = None  # last reading
        self._busy_at = None  # legs last seen moving

    def status(self):
        return {"state": self.state, "mv": self.mv, "charging": self.charging}

    def step(self, now):
        self.charging = bool(self._charging())
        if self.state == EMPTY and self.charging:
            self._change(LOW, now)
        if self._busy():
            self._busy_at = now
        elif self._due(now):
            self._sample(now)
        if self.state == EMPTY and not self.charging and not self._busy() and not self._usb():
            self._power_off(WAKE_MS)

    def _due(self, now):
        settled = self._busy_at is None or _diff(now, self._busy_at) >= SETTLE_MS
        return settled and (self._at is None or _diff(now, self._at) >= EVERY_MS)

    def _sample(self, now):
        self._at = now
        self.mv = mv = self._read_mv()
        self._readings = (self._readings or [mv] * (CONFIRM - 1)) + [mv]  # the first one counts alone
        del self._readings[:-CONFIRM]
        r = self._readings
        empty_mv = LOW_MV if self._woke else EMPTY_MV
        self._woke = False
        if all(v < empty_mv for v in r) and not self.charging:
            self._change(EMPTY, now)
        elif all(v < LOW_MV for v in r) and self.state == OK:
            self._change(LOW, now)
        elif all(v >= CHARGED_MV for v in r):
            self._change(OK, now)

    def _change(self, state, now):
        was = self.state
        if state == was:
            return
        self.state = state
        if state == EMPTY:
            mover.block(REASON)
            self._park()
        elif was == EMPTY:
            mover.unblock()
        elif state == LOW:
            self._sound()


_watch = None
_state = {"running": False, "gen": 0, "touched": False}


def _get():
    global _watch
    if _watch is None:
        dozed, _state["touched"] = _resume()
        _watch = Watch(woke=_hw.woke_from_sleep() and not dozed)
    return _watch


def _run(w, gen):
    while _state["running"] and _state["gen"] == gen:
        try:
            w.step(_ticks())
        except Exception as e:
            print("power:", repr(e))
        time.sleep_ms(STEP_MS)


def start():
    """Take a first reading now (an empty, uncharged pack powers off right here), then keep
    watching from a thread; False if already running."""
    if _state["running"]:
        return False
    w = _get()
    w.step(_ticks())
    _state["running"] = True
    _state["gen"] += 1
    try:
        _thread.stack_size(STACK)
        _thread.start_new_thread(_run, (w, _state["gen"]))
    except Exception:
        _state["running"] = False
        raise
    return True


def stop():
    _state["running"] = False


def state():
    """OK, LOW or EMPTY."""
    return _get().state


def woke_by_touch():
    """True when this boot is a doze ended by a touch on the belly pad."""
    _get()
    return _state["touched"]


def status():
    return _get().status()
