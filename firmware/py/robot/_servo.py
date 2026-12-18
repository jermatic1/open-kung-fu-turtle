from . import _hw

IDLE = 9000
CHANNELS = 4


def servo(pin, pv, rot_power=0, rot_timer=0):
    words = [IDLE] * CHANNELS
    words[pin - 38] = round(rot_power) << 24 | round(rot_timer) << 16 | round(pv)
    _hw.motor_set(*words)
