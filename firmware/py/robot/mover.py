"""Non-blocking leg motion: the one ticker job that writes leg targets.

Commands replace the current program (keyframes, walk, hold) and tick() steps it every 20 ms.
Angles are degrees in legs.ORDER; keyframes must be angles the pots can read, but a move may
pass through a pot's gap. "companion" commands are refused while an app program is busy or
within QUIET_S seconds of the last "app" command; block() refuses everything but "power"
commands (robot.power parking an empty battery).
"""
import time

import turtle_motor

from robot import _hw, gait, legs
from robot._ticker import TICK_MS, ticker

RAMP_S = 0.4
HOLD_S = 0.3
QUIET_S = 10
STAND = (0, 0, 0, 0)
_COAST = "coast"

_prog = None
_pose = None
_fault = None
_last_app_ms = None
_command_id = 0
_blocked = None


def _now_ms():
    return time.ticks_ms()


def _since_s(t0, now):
    return time.ticks_diff(now, t0) / 1000


class _Hold:
    kind = "hold"
    busy = False

    def __init__(self, pose, cfg, chs, source):
        self.pose, self.cfg, self.chs, self.source = list(pose), cfg, chs, source

    def start(self, now):
        pass

    def step(self, now):
        return self.pose, None


class _Frames:
    kind = "frames"
    busy = True

    def __init__(self, start, frames, then, cfg, chs, source, level=None):
        self.from_pose, self.frames, self.then = list(start), frames, then
        self.cfg, self.chs, self.source, self.level = cfg, chs, source, level

    def start(self, now):
        self.t0 = now

    def step(self, now):
        t = time.ticks_diff(now, self.t0)
        prev = self.from_pose
        for ms, target in self.frames:
            if t < ms:
                f = t / ms
                return [self._towards(ch, a, b, f) for ch, a, b in zip(self.chs, prev, target)], None
            t -= ms
            prev = target
        if self.then == _COAST:
            return prev, _COAST
        if self.then == "hold":
            return prev, _Hold(prev, self.cfg, self.chs, self.source)
        return prev, self.then


    def _towards(self, ch, a, b, f):
        """The interpolated angle, the short way round (a keyframe more than half a turn from
        the previous one takes the other way), except that a leg entering the pot's gap is sent
        straight to the keyframe beyond it: the motor crosses the gap blind and seeks again."""
        deg = a + _short(b - a) * f
        return b if legs.in_gap(ch, deg, self.cfg) else deg


def _short(delta):
    """delta wrapped into (-180, 180]: the short way round between two leg angles."""
    delta = (delta + 180) % 360 - 180
    return 180 if delta == -180 else delta


class _Walk:
    """Trot whose left and right amplitudes slide from the previous walk's values over RAMP_S.
    From a held pose, walk() first glides to the stand pose (a _Frames program hands over to
    the _Walk). Targets of 0, 0 are a stop: once ramped down it hands over to `after` or the
    stand pose."""
    kind = "walk"
    busy = True

    def __init__(self, left, right, period, seconds, cfg, chs, source, prev=None, after=None):
        self.left, self.right, self.period, self.seconds = left, right, period, seconds
        self.cfg, self.chs, self.source, self.after = cfg, chs, source, after
        if prev:
            self.left0, self.right0, self.phase, self.last = prev.left_now, prev.right_now, prev.phase, prev.last
        else:
            self.left0, self.right0, self.phase, self.last = 0, 0, 0, None
        self.left_now, self.right_now = self.left0, self.right0

    def start(self, now):
        self.t0 = now
        if self.last is None:
            self.last = now

    def stopping(self, after=None):
        return _Walk(0, 0, self.period, None, self.cfg, self.chs, self.source, self, after)

    def step(self, now):
        self.phase += _since_s(self.last, now) / self.period
        self.last = now
        t = _since_s(self.t0, now)
        f = min(1, t / RAMP_S)
        self.left_now = self.left0 + (self.left - self.left0) * f
        self.right_now = self.right0 + (self.right - self.right0) * f
        pose = gait.pose(self.phase, self.left_now, self.right_now)
        if self.left == 0 and self.right == 0 and f >= 1:
            return pose, self.after or _Hold(STAND, self.cfg, self.chs, self.source)
        if self.seconds is not None and t >= self.seconds:
            return pose, self.stopping()
        return pose, None


class _Job:
    def tick(self):
        tick()


_job = _Job()


def _motor_cfg():
    return _hw.load_motor_cfg(), legs.channels()


def _check(cfg, chs, angles):
    angles = [float(a) for a in angles]
    if len(angles) != len(chs):
        raise ValueError("need %d angles" % len(chs))
    for ch, a in zip(chs, angles):
        legs.deg_to_pv(ch, a, cfg)
    return angles


def block(reason):
    """Refuse app and companion commands (they return False) until unblock(); "power" ones run."""
    global _blocked
    _blocked = reason


def unblock():
    global _blocked
    _blocked = None


def blocked():
    """Why commands are refused, or None."""
    return _blocked


def _claim(source):
    """False if a command must be refused: companion commands while the app has the legs, and
    all but "power" commands while block()ed; app commands record their time. Every accepted
    command bumps command_id()."""
    global _last_app_ms, _fault, _command_id
    if source not in ("app", "companion", "power"):
        raise ValueError("source must be 'app', 'companion' or 'power'")
    if _blocked is not None and source != "power":
        return False
    if source == "companion":
        p = _prog
        if p is not None and p.busy and p.source == "app":
            return False
        idle = app_idle_s()
        if idle is not None and idle < QUIET_S:
            return False
    elif source == "app":
        _last_app_ms = _now_ms()
    _command_id += 1
    if _fault is not None:
        _fault = None
        for ch in range(4):
            turtle_motor.clear_fault(ch)
    return True


_level0 = None  # the configured max_level while a program raises it


def _apply_level(level):
    """Raise the motor power cap to `level` for a program, or restore the configured one."""
    global _level0
    if level is None:
        if _level0 is not None:
            turtle_motor.tune(max_level=_level0)
            _level0 = None
        return
    if _level0 is None:
        _level0 = turtle_motor.tune()["max_level"]
    turtle_motor.tune(max_level=level)


def _start(prog):
    global _prog
    _apply_level(getattr(prog, "level", None))
    prog.start(_now_ms())
    _prog = prog
    ticker.add(_job)


def _walking():
    p = _prog
    return p if isinstance(p, _Walk) else None


def play(frames, then="hold", source="app", level=None):
    """Move through [(seconds, [a0, a1, a2, a3]), ...] keyframes, then "hold" or "coast".
    `level` raises the motor power cap (turtle_motor max_level) while the frames play."""
    if not _claim(source):
        return False
    if then not in ("hold", _COAST):
        raise ValueError("then must be 'hold' or 'coast'")
    cfg, chs = _motor_cfg()
    frames = [(int(s * 1000), _check(cfg, chs, a)) for s, a in frames]
    w = _walking()
    if w:
        _start(w.stopping(_Frames(STAND, frames, then, cfg, chs, source, level)))
    else:
        _start(_Frames(_start_pose(frames), frames, then, cfg, chs, source, level))
    return True


def _start_pose(frames):
    """Where a keyframe program starts from: the commanded pose, else the measured legs; a leg
    whose pot reads inside its gap starts from the first keyframe (the motor leaves the gap)."""
    start = _pose if _pose is not None else legs.angles()
    return [a if a is not None else b for a, b in zip(start, frames[0][1])]


def hold(angles, source="app"):
    """Go to `angles` over HOLD_S and hold them."""
    return play([(HOLD_S, angles)], "hold", source)


def walk(left, right, period=1.0, seconds=None, source="app", first=None, level=None):
    """Trot with per-side amplitudes in degrees (see gait.pose), or retune the running walk
    smoothly. Opposite signs spin in place; 0, 0 stops. `first` is a keyframe list to play (at
    motor power cap `level`) before the walk starts; without it a leg pose is first held back
    to standing."""
    if not _claim(source):
        return False
    w = _walking()
    if left == 0 and right == 0:
        if w:
            _start(w.stopping())
        return True
    if period <= 0:
        raise ValueError("period must be positive")
    cfg, chs = _motor_cfg()
    left, right = float(left), float(right)
    _check(cfg, chs, (left, right, left, right))
    _check(cfg, chs, (-left, -right, -left, -right))
    prog = _Walk(left, right, period, seconds, cfg, chs, source, w)
    if w:
        pass
    elif first:
        frames = [(int(s * 1000), _check(cfg, chs, a)) for s, a in first]
        prog = _Frames(_start_pose(frames), frames, prog, cfg, chs, source, level)
    elif _pose is not None and max(abs(a) for a in _pose) > 1:
        prog = _Frames(_pose, [(int(HOLD_S * 1000), list(STAND))], prog, cfg, chs, source)
    _start(prog)
    return True


def drive(left, right, timeout_s=0.8):
    """Walk until drive() is not called again within timeout_s (dead-man). 0, 0 stops."""
    w = _walking()
    return walk(left, right, w.period if w else 1.0, timeout_s)


def stop_walk(source="app"):
    """Ramp a walk down to the stand pose and hold it."""
    return walk(0, 0, source=source)


def stop(source="app"):
    """Ramp down if walking, otherwise hold wherever the legs are commanded now."""
    if not _claim(source):
        return False
    p = _prog
    if isinstance(p, _Walk):
        _start(p.stopping())
    elif isinstance(p, _Frames):
        if _pose is None:
            coast()
        else:
            _start(_Hold(_pose, p.cfg, p.chs, p.source))
    return True


def coast():
    """Let every leg go limp and drop the program. Safe from any thread at any time."""
    global _prog, _pose
    _prog = None
    _pose = None
    for ch in range(4):
        turtle_motor.coast(ch)
    ticker.remove(_job)
    _apply_level(None)


def tick():
    global _prog, _pose, _fault
    p = _prog
    if p is None:
        return
    try:
        faults = turtle_motor.faults()
        if any(faults):
            coast()
            _fault = tuple(faults)
            return
        now = _now_ms()
        pose, nxt = p.step(now)
        for ch, deg in zip(p.chs, pose):
            turtle_motor.set_target(ch, legs.deg_to_pv(ch, deg, p.cfg))
        if _prog is None:
            coast()
            return
        _pose = [(a + 180) % 360 - 180 for a in pose]  # a turn over the top ends where it began
        if nxt is None or _prog is not p:
            return
        if nxt == _COAST:
            coast()
        else:
            _apply_level(getattr(nxt, "level", None))
            nxt.start(now)
            _prog = nxt
    except Exception as e:
        coast()
        _fault = "%s: %s" % (type(e).__name__, e)


def busy():
    """True while a program is moving the legs (not while merely holding)."""
    p = _prog
    return p is not None and p.busy


def wait(timeout=None):
    """Sleep until not busy; False on timeout. Raises RuntimeError if a fault stopped the legs."""
    t0 = _now_ms()
    while busy():
        if timeout is not None and _since_s(t0, _now_ms()) >= timeout:
            return False
        _hw.sleep_ms(TICK_MS)
    if _fault is not None:
        raise RuntimeError("motor fault: %s" % (_fault,))
    return True


def command_id():
    """Count of accepted commands; compare to tell whether a newer command replaced yours."""
    return _command_id


def app_idle_s():
    """Seconds since the last "app" command, or None if there has been none."""
    t = _last_app_ms
    return None if t is None else _since_s(t, _now_ms())


def status():
    p = _prog
    idle = app_idle_s()
    return {
        "program": p.kind if p else None, "busy": busy(), "holding": p is not None and not p.busy,
        "source": p.source if p else None, "fault": _fault,
        "app_idle_ms": None if idle is None else int(idle * 1000),
    }
