"""Trot gait for the single-joint legs.

Each leg follows a trapezoid wave (swing to +amp, hold, back to 0, hold, swing to -amp, hold,
back to 0). Diagonal pairs run half a cycle apart and each rear leg leads its partner slightly,
so the body rocks from one diagonal to the other. Each side has its own amplitude: negate both
to reverse, give them opposite signs to spin in place.
"""

# Wave keypoints: (position in sixteenths of a cycle, fraction of the amplitude).
_KEYS = ((0, 0), (1, 1), (4, 1), (5, 0), (10, 0), (11, -1), (14, -1), (15, 0), (16, 0))
# Cycle delay per leg in sixteenths, in legs.ORDER (front_left, front_right, rear_left, rear_right).
PHASE = (0, 8, 7, 15)


def wave(t):
    """Wave value in -1..1 at cycle position t (period 1)."""
    pos = (t % 1) * 16
    for (x0, y0), (x1, y1) in zip(_KEYS, _KEYS[1:]):
        if pos <= x1:
            return y0 + (y1 - y0) * (pos - x0) / (x1 - x0)
    return 0


def pose(t, left, right):
    """Leg angles (legs.ORDER) at cycle position t for per-side amplitudes in degrees.
    left > right turns right."""
    amps = (left, right, left, right)
    return [a * wave(t - p / 16) for a, p in zip(amps, PHASE)]


def walk(seconds, left=25, right=None, period=1.0):
    """Walk for `seconds` (right defaults to left), then return to the stand pose (see
    robot.mover)."""
    from robot import mover

    mover.walk(left, left if right is None else right, period, seconds=seconds)
    try:
        mover.wait()
    except BaseException:
        mover.coast()
        raise
