"""Named leg routines for the app's action buttons and the companion.

Each entry is (name, label, then, routine, options): routine is a keyframe list for
mover.play, or (seconds, fn) where fn(source, first) starts something non-blocking on the mover
after the `first` keyframes and returns its result. Angles are degrees in legs.ORDER
(front_left, front_right, rear_left, rear_right); 0 is straight down and positive swings the
foot forward. The legs turn a full circle: a step between keyframes goes the short way round, so
a sweep of half a turn or more needs intermediate keyframes. Each pot has a gap of about 20
degrees where it reads nothing, straight out behind the front hips (about 70..110 backward) and in front of the rear
hips (about 65..85 forward): a keyframe cannot sit in a gap, but a move may cross one (the
motor pushes through blind, and the mover jumps the leg to the segment's end keyframe).

Options: sound (buzzer tune played at the start), level (motor power cap while it plays, for
fast moves), stunt (full-power moves that throw the robot around; soft floor, supervised) and
ends (the posture the routine leaves the robot in; standing unless given).

Every action starts from standing: play() first plays the way back to standing from wherever
the robot is (recovery()). The rule behind it: a foot under the body must never be dragged back
along the floor, because that levers the body up onto that end (rear feet make a sit, front
feet a headstand); such a leg swings up, over and down behind instead, landing outward and
lifting. A body already upright on one end (IMU) is first tipped onto its feet; on its back it
kicks itself over onto its feet.
"""
from robot import _hw, legs, motion, mover

STAND = [0, 0, 0, 0]
TUCK = [-15, -15, 15, 15]  # feet under the body, a steadier stance
FLAT = [90, 90, -90, -90]
CURL = [40, 40, 40, 40]  # coasting legs sag further; stays clear of the rear gap
LEGS_UP = [165, 165, -165, -165]  # on the belly, all four legs in the air
FULL = 100
STUNT = {"level": FULL, "stunt": True}
STANDING = "standing"


def _repeat(n, frames):
    return frames * n


def _spin(source, first):
    return mover.walk(20, -20, 1.0, seconds=3, source=source, first=first, level=90)


# Sitting upright and the headstand work the same way: one pair of legs slides its feet under
# the body until that end of the body rests on the floor, then sweeps back to the standing
# angle; with the feet on the floor that levers the body upright on that end. Sliding the feet
# under the body again lays it back down on the other pair of feet, and the only way up from
# there is over the top: the legs swing up, over and down behind (crossing the pot gap in the
# air), land beyond the body and lift it.
SIT_LOW = [0, 0, 55, 55]  # rear feet slid forward: rump on the floor, just short of the gap
NOSE_LOW = [-55, -55, 0, 0]  # front feet slid back: nose on the floor


def _down(low):
    return [(0.6, low), (0.3, low)]


def _lever():
    return [(1.0, STAND), (0.3, STAND)]


INWARD = [-1, -1, 1, 1]  # sign of a leg angle that puts the foot under the body, in legs.ORDER
INWARD_DEG = 25  # a foot further under the body than this swings over the top, never along the floor
GAP_INWARD = [-90, -90, 75, 75]  # a leg whose pot reads nothing is in its gap, which is well inward
TIP_DEG = 55  # feet slid this far under an upright body tip it onto the other pair
OVER = [(0.4, 120), (0.4, 180), (0.5, 270), (0.6, 360), (0.3, 360)]  # up, over, down, land, settle


def _over(sign, pair):
    return [(t, [sign * deg if ch in pair else 0 for ch in range(4)]) for t, deg in OVER]


RUMP_DOWN = _down(SIT_LOW)
SIT_UP = RUMP_DOWN + _lever()  # standing -> upright on the rump
UNSIT = RUMP_DOWN + _over(1, (2, 3))  # upright on the rump -> standing
NOSE_DOWN = _down(NOSE_LOW)
HEADSTAND_UP = NOSE_DOWN + _lever()
UNHEADSTAND = NOSE_DOWN + _over(-1, (0, 1))
TILT_DEG = 45  # pitch beyond this: upright on its rump (nose up, positive) or on its nose
ON_BACK_DEG = 120  # roll beyond this: on its back

# Pee lifts the rear right leg. To balance on the other three the weight goes forward and
# left of it first: front feet a little back, rear left foot further behind, so the centre of
# mass sits inside the front-left / front-right / rear-left triangle without nosing over.
PEE_STANCE = [-25, -25, -35, -10]
PEE_UP = [-25, -25, -35, -100]
PEE = ([(0.7, PEE_STANCE), (0.8, PEE_UP), (1.2, PEE_UP)]
       + _repeat(6, [(0.12, [-25, -25, -35, -90]), (0.12, [-25, -25, -35, -110])])
       + [(0.6, PEE_STANCE), (0.6, STAND)])

# Shake hands from a partial sit: rump on the floor, so the front left foot and the rump carry
# the body while the right paw is offered.
PAW = [0, 70, 55, 55]
SHAKE = (RUMP_DOWN + [(0.5, PAW)]
         + _repeat(3, [(0.3, [0, 55, 55, 55]), (0.3, [0, 85, 55, 55])])
         + [(0.4, SIT_LOW)] + _over(1, (2, 3)))

# The rear legs are the only lever that rolls the body (measured on the robot). Onto the back:
# sit, then keep sweeping the rear feet back and the body goes over nose-up. Back onto the feet:
# from flat on the back, a fast forward kick of the rear legs into the floor flips it upright.
TEETER = RUMP_DOWN + [(1.0, STAND), (0.5, STAND)]  # nose up, balanced on the rump
GO_OVER = [(1.0, [0, 0, -45, -45]), (1.0, [0, 0, -90, -90]), (0.5, [0, 0, -90, -90])]
TIP_OVER = TEETER + GO_OVER
KICK_UP = [(1.0, STAND), (0.5, STAND), (0.4, [0, 0, 180, 180]), (0.5, [0, 0, 180, 180])]
PLAIN = [(0.6, STAND), (0.4, STAND)]
LEAN_LEFT = [90, 0, -90, 0]  # the left legs lie flat, so that side sinks to the floor
LEAN_RIGHT = [0, 90, 0, -90]
SWAY = [(0.5, LEAN_LEFT), (0.3, LEAN_LEFT), (0.4, STAND), (0.5, LEAN_RIGHT), (0.3, LEAN_RIGHT),
        (0.4, STAND)]
# Staggers to each side, rears up and teeters, then swoons over backward and lies limp on its back.
FAINT = SWAY + TEETER + [(1.0, STAND)] + GO_OVER
# The lie-down after power-up. The legs are limp and splayed at random then, and a lone leg
# sweeping through straight-down on its way to FLAT levers that corner up and can roll the robot
# onto its back, so it stands first (all legs under the body together) and sinks from there.
REST = [(1.0, STAND), (0.3, STAND), (1.5, FLAT), (0.3, FLAT)]
REST_STILL_DPS = 20  # gyro under this on every axis: not in a hand
REST_LEVEL_G = 0.7  # accel on the body's up axis at least this: on its feet or belly, near level


_ACTIONS = (
    ("stand", "Stand", "hold", PLAIN, {}),
    ("sit", "Sit", "hold", SIT_UP, {"level": 90, "ends": "sitting"}),
    ("lie_down", "Lie down", "coast", [(1.2, FLAT), (0.5, FLAT)], {"ends": "flat"}),
    ("wave", "Wave", "hold",
     SIT_UP + [(0.6, [0, 100, 0, 0])]
     + _repeat(3, [(0.3, [0, 75, 0, 0]), (0.3, [0, 125, 0, 0])])
     + [(0.4, [0, 100, 0, 0]), (0.5, STAND)] + UNSIT, {"sound": "g5:2 c6:2 e6:2", "level": 90}),
    ("shake_hands", "Shake hands", "hold", SHAKE, {"level": 90}),
    ("stretch", "Stretch", "hold",
     [(1.5, [45, 45, -45, -45]), (1.0, [45, 45, -45, -45]), (1.2, STAND)], {}),
    ("wiggle", "Wiggle", "hold",
     _repeat(4, [(0.15, [12, -12, 12, -12]), (0.15, [-12, 12, -12, 12])]) + [(0.3, STAND)], {}),
    ("dance", "Dance", "hold",
     _repeat(3, [(0.3, [20, -20, -20, 20]), (0.3, STAND), (0.3, [-20, 20, 20, -20]), (0.3, STAND)])
     + _repeat(4, [(0.25, [25, -25, -25, 25]), (0.25, [-25, 25, 25, -25])])
     + [(0.4, STAND)], {"sound": "c6:2 e6:2 g6:2 c6:2"}),
    ("twist", "Twist", "hold",
     _repeat(2, [(0.4, [30, -30, 30, -30]), (0.4, [-30, 30, -30, 30])]) + [(0.4, STAND)], {}),
    ("bounce", "Bounce", "hold",
     [(0.15, [a, a, a, a]) for d in (45, 36, 27, 18, 9) for a in (d, -d)] + [(0.3, STAND)],
     {"level": 80}),
    ("shiver", "Shiver", "hold",
     _repeat(12, [(0.08, [-10, -20, 20, 10]), (0.08, [-20, -10, 10, 20])]) + [(0.3, STAND)],
     {"sound": "e5:4 d5:4 c5:8"}),
    ("spin", "Spin", "hold", (3 + mover.RAMP_S, _spin), {}),
    ("kick", "Kick", "hold",
     [(0.5, [-50, -10, 15, 15]), (0.15, [80, -10, 15, 15]), (0.15, [210, -10, 15, 15]),
      (0.6, [210, -10, 15, 15]), (0.4, [80, -10, 15, 15]), (0.4, [-50, -10, 15, 15]),
      (0.5, STAND)], {"level": 90, "sound": "c6:2"}),
    ("pee", "Pee", "hold", PEE, {"sound": "c6:2 c6:2 c6:2 c6:2 c6:2 c6:2"}),
    ("headstand", "Headstand", "hold",
     HEADSTAND_UP + [(1.0, STAND)]
     + _repeat(3, [(0.25, [0, 0, -20, 20]), (0.25, [0, 0, 20, -20])])
     + [(0.4, STAND)] + UNHEADSTAND, dict(STUNT, sound="c6:2 e6:2 g6:2 c6:2")),
    ("faint", "Faint", "coast", FAINT, {"level": 90, "sound": "g5:4 e5:4 c5:8", "ends": "back"}),
    ("sleep", "Sleep", "coast", [(1.5, CURL), (0.5, CURL)], {"ends": "curled"}),
    ("flip", "Flip", "hold", TIP_OVER, dict(STUNT, level=90, sound="c6:2 e6:2 g6:2 c6:2", ends="back")),
    ("somersault", "Somersault", "hold", TIP_OVER + KICK_UP + PLAIN,
     dict(STUNT, sound="c6:2 e6:2 g6:2 c6:2")),
)
ACTIONS = {a[0]: a for a in _ACTIONS}

_started = None  # (mover command id, posture it ends in, source) of the last action started


def seconds(name):
    """Seconds the routine itself takes, from standing."""
    routine = ACTIONS[name][3]
    if isinstance(routine, tuple):
        return routine[0]
    return sum(s for s, _ in routine)


def catalog():
    """[{"name", "label", "seconds", "stunt"}] in display order."""
    return [{"name": a[0], "label": a[1], "seconds": round(seconds(a[0]), 2),
             "stunt": bool(a[4].get("stunt"))} for a in _ACTIONS]


def posture():
    """What the robot rests on, from the IMU: STANDING (on its feet, or at least level),
    "sitting" (upright on its rump), "headstand" or "back". With the IMU off, the posture the last
    action left ("flat", "curled", ... as well), or None when that is unknown: nothing played
    yet, the action is still playing, it faulted, or another command has moved the legs since."""
    tilt = motion.tilt()
    if tilt is None:
        s = _started
        if s is None or mover.command_id() != s[0] or mover.busy() or mover.status()["fault"]:
            return None
        return s[1]
    roll, pitch = tilt
    if pitch > TILT_DEG:
        return "sitting"
    if pitch < -TILT_DEG:
        return "headstand"
    if abs(roll) > ON_BACK_DEG:  # roll means nothing while pitched upright, so it is checked last
        return "back"
    return STANDING


def recovery():
    """(keyframes, level) that bring the robot back to standing before a routine starts: empty
    when the routine's own first keyframe can simply be reached from here. Upright on one end,
    that end's feet first slide under the body to tip it onto the other pair; then every leg
    whose foot is under the body swings over the top while the others keep still."""
    p = posture()
    if p == "back":
        return KICK_UP, FULL
    pose = [g if a is None else a for a, g in zip(legs.angles(), GAP_INWARD)]
    frames = []
    if p in ("sitting", "headstand"):
        pair = (2, 3) if p == "sitting" else (0, 1)
        pose = [INWARD[i] * max(TIP_DEG, INWARD[i] * a) if i in pair else a for i, a in enumerate(pose)]
        frames += [(0.6, pose), (0.3, pose)]
    over = [i for i, a in enumerate(pose) if INWARD[i] * a > INWARD_DEG]
    for t, deg in OVER if over else ():
        pose = [INWARD[i] * deg if i in over else a for i, a in enumerate(pose)]
        frames.append((t, pose))
    return frames, (90 if frames else None)


def rest():
    """Stand, lie down slowly and let the legs go limp, the way a Bittle settles after power-up. Only
    when the robot is level, still and off the USB cable (a reset in a hand or on an edge never
    moves a leg, and lying down onto the plug rolls it over): True when it lay down. Starts the
    IMU if needed and waits for it to settle."""
    if _hw.usb_connected():
        return False
    if not motion.running():
        motion.start_rpy()
    _hw.sleep_ms(motion.LATCH_MS)
    return _level_and_still() and bool(mover.play(REST, "coast", "app"))


def park():
    """The battery is empty: lie down and go limp when level and still on the floor, otherwise
    just go limp. Runs as a "power" command, so it is not refused while moves are blocked."""
    if motion.running() and _level_and_still():
        return bool(mover.play(REST, "coast", "power"))
    mover.coast()
    return False


def _level_and_still():
    if _hw.imu_status()["az"] < REST_LEVEL_G:  # raw gravity: trusted before the fused angles settle
        return False
    return max(abs(g) for g in motion.gyro()) <= REST_STILL_DPS


def _sound(tune):
    from robot import buzzer, settings

    if settings.get()["sounds"]:
        buzzer.music(tune)


def play(name, source="app"):
    """Start an action without blocking: the seconds it will take, or False if the mover
    refused. KeyError if unknown."""
    global _started
    _, _, then, routine, opts = ACTIONS[name]
    ends = opts.get("ends", STANDING)
    if ends != STANDING and posture() == ends:
        routine = [(0.3, routine[-1][1])]  # already there: just settle
        first, level = [], None
    else:
        first, level = recovery()
    level = max(level or 0, opts.get("level") or 0) or None
    if isinstance(routine, tuple):
        total = routine[0] + sum(s for s, _ in first)
        ok = routine[1](source, first)
    else:
        total = sum(s for s, _ in first + routine)
        ok = mover.play(first + routine, then, source, level=level)
    if not ok:
        return False
    _started = (mover.command_id(), ends, source)
    if opts.get("sound"):
        _sound(opts["sound"])
    return total


def busy():
    """True while the last app action is still moving and no command has replaced it."""
    s = _started
    return s is not None and s[2] == "app" and mover.busy() and mover.command_id() == s[0]
