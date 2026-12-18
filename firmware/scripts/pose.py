#!/usr/bin/env python3
"""Capture a leg pose from the robot by posing it by hand.

    python3 -I scripts/pose.py <host>

Pauses the companion, lets the legs go limp, waits for Enter, then prints the leg angles in
legs.ORDER (front_left, front_right, rear_left, rear_right) as an actions.py pose. A leg whose
pot reads inside its dead zone prints as None: that position cannot be held with feedback.
"""
import json
import sys
import time
import urllib.request

ROBOT_CODE = """
from robot import legs
import turtle_motor
print("POSE", legs.angles(), list(turtle_motor.feedback()))
"""


def http(host, method, path, body=None):
    req = urllib.request.Request("http://%s%s" % (host, path), data=body, method=method,
                                 headers={"Content-Type": "application/json"} if body else {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    host = sys.argv[1]
    companion = json.loads(http(host, "GET", "/api/companion"))
    was_on = companion["settings"]["enabled"]
    if was_on:
        http(host, "POST", "/api/companion", json.dumps({"enabled": False}).encode())
    http(host, "POST", "/api/stop")
    try:
        input("Legs are limp. Pose the robot, hold it there, then press Enter...")
        http(host, "GET", "/api/log")  # drain
        http(host, "POST", "/api/run", ROBOT_CODE.encode())
        log = b""
        for _ in range(20):
            time.sleep(0.3)
            log += http(host, "GET", "/api/log")
            if b"POSE" in log:
                break
        line = [l for l in log.decode(errors="replace").splitlines() if "POSE" in l]
        if not line:
            sys.exit("robot did not answer: %s" % log.decode(errors="replace")[-300:])
        angles, pots = line[-1].split("POSE", 1)[1].strip().split("] [")
        angles = [None if a.strip() == "None" else round(float(a)) for a in angles.strip("[ ").split(",")]
        print("pose (front_left, front_right, rear_left, rear_right):", angles)
        print("pot counts:", "[" + pots)
        if None in angles:
            print("a leg reads None: that position is inside its pot dead zone and cannot be held")
    finally:
        if was_on:
            http(host, "POST", "/api/companion", json.dumps({"enabled": True}).encode())


if __name__ == "__main__":
    main()
