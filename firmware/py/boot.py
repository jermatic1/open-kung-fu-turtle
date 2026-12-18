import builtins
import sys

import robot
from robot import _hw

sys.path[:] = ["/my", ".frozen", "/lib"]

builtins.robot = robot

try:
    _hw.release_holds()
    _hw.motor_init()
except Exception as e:
    print("motor_init failed:", e)
