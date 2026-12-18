"""Leg positions in degrees: 0 is straight down, positive swings the foot forward.

Channel mapping, direction and the straight-down reference come from /motor_cfg.json
("legs", "forward_sign", "down"; "down_guess" is used until calibration has run).
"""
import turtle_motor

from robot import _hw

COUNTS_PER_REV = 3460
COUNTS_PER_DEG = COUNTS_PER_REV / 360
PV_MIN = 100
PV_MAX = 3360
ORDER = ("front_left", "front_right", "rear_left", "rear_right")


def _cfg():
    return _hw.load_motor_cfg()


def channels():
    legs = _cfg().get("legs", {})
    return [legs.get(name, i) for i, name in enumerate(ORDER)]


def _down(cfg):
    return cfg.get("down") or cfg.get("down_guess")


def deg_to_pv(ch, deg, cfg=None):
    cfg = cfg or _cfg()
    pv = _down(cfg)[ch] + cfg["forward_sign"][ch] * deg * COUNTS_PER_DEG
    pv = int(pv) % COUNTS_PER_REV
    if not PV_MIN <= pv <= PV_MAX:
        raise ValueError("leg %d at %s deg falls in the pot dead zone" % (ch, deg))
    return pv


def in_gap(ch, deg, cfg=None):
    """True if the pot cannot read this angle (its wiper is off the track there)."""
    try:
        deg_to_pv(ch, deg, cfg)
    except ValueError:
        return True
    return False


def pv_to_deg(ch, pv, cfg=None):
    cfg = cfg or _cfg()
    delta = (pv - _down(cfg)[ch]) * cfg["forward_sign"][ch]
    delta = (delta + COUNTS_PER_REV / 2) % COUNTS_PER_REV - COUNTS_PER_REV / 2
    return delta / COUNTS_PER_DEG


def angles():
    """Current leg angles in ORDER, or None for a leg whose pot reads invalid."""
    cfg = _cfg()
    fb = turtle_motor.feedback()
    return [pv_to_deg(ch, fb[ch], cfg) if PV_MIN <= fb[ch] <= PV_MAX else None
            for ch in channels()]


def hold(degs, seconds):
    """Drive the legs (ORDER) to degs, hold them for `seconds` and return, still holding."""
    from robot import mover

    mover.hold(degs)
    try:
        mover.wait()
        _hw.sleep_ms(int(seconds * 1000))
        mover.wait()  # raises if a fault coasted the legs meanwhile
    except BaseException:
        mover.coast()
        raise


def coast():
    from robot import mover

    mover.coast()
