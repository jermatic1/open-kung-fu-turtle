"""Robot API on the turtle_motor and turtle_imu C modules."""
import binascii

import machine

from . import adc, battery, buzzer, led, light, motion, touch
from ._servo import servo

VERSION = "open-kung-fu-turtle-0.1.0"


def model():
    return "KT2"


def version():
    return VERSION


def hw():
    return "h"


def id():
    return binascii.hexlify(machine.unique_id()).decode()


def stop():
    return True
