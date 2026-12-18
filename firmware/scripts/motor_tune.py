#!/usr/bin/env python3
"""Measure how smoothly one leg follows a slow move, for tuning turtle_motor's seek law.

    python3 -I scripts/motor_tune.py <host> [--set KEY=VALUE ...] [--leg 0] [--deg 40]
                                     [--seconds 1.0] [--csv out.csv]

The robot stands; the leg swings to `deg` and back, each way over `seconds`, while the
firmware traces (feedback, ramp target, level) at 1 kHz. Prints tracking error and a
stop count (spans of >= 25 ms where the target moved but the leg did not). --set applies
turtle_motor.tune() keys for the run only; the previous values are restored afterwards.
"""
import argparse
import json
import sys
import time
import urllib.request

ROBOT_CODE = """
import struct, time, turtle_motor
from robot import mover, legs
old = turtle_motor.tune()
changes = %(changes)s
if changes:
    turtle_motor.tune(**changes)
ch = legs.channels()[%(leg)d]
pose = [0, 0, 0, 0]
out = list(pose)
out[%(leg)d] = %(deg)d
mover.play([(0.4, pose), (0.3, pose)])
mover.wait()
turtle_motor.trace(ch, %(ms)d)
mover.play([(%(seconds)f, out), (%(seconds)f, pose)])
mover.wait()
while turtle_motor.trace_data() is None:
    time.sleep_ms(20)
data = turtle_motor.trace_data()
turtle_motor.tune(**{k: old[k] for k in changes})
import os
try:
    os.mkdir("/rec")
except OSError:
    pass
with open("/rec/motor_trace.csv", "w") as f:
    f.write("fb,target,level\\n")
    for i in range(0, len(data), 6):
        f.write("%%d,%%d,%%d\\n" %% struct.unpack("<hhh", data[i:i + 6]))
print("TRACE_DONE", len(data) // 6)
"""


def http(host, method, path, body=None):
    req = urllib.request.Request("http://%s%s" % (host, path), data=body, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def parse_set(items):
    out = {}
    for item in items:
        k, _, v = item.partition("=")
        out[k] = int(v) if v.lstrip("-").isdigit() else float(v)
    return out


def metrics(rows):
    errs = [t - fb for fb, t, _ in rows]
    rms = (sum(e * e for e in errs) / len(errs)) ** 0.5
    stops, run = 0, 0
    for i in range(1, len(rows)):
        moving_target = rows[i][1] != rows[i - 1][1]
        still = abs(rows[i][0] - rows[i - 1][0]) <= 1
        run = run + 1 if moving_target and still else 0
        if run == 25:
            stops += 1
    reversals = sum(1 for i in range(1, len(rows))
                    if rows[i][2] * rows[i - 1][2] < 0)
    driven = sum(1 for r in rows if r[2] != 0)
    return {"rms_err": round(rms, 1), "max_err": max(abs(e) for e in errs), "stops": stops,
            "reversals": reversals, "driven_ms": driven, "samples": len(rows)}


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("host")
    p.add_argument("--set", nargs="+", action="extend", default=[], metavar="KEY=VALUE")
    p.add_argument("--leg", type=int, default=0, help="index in legs.ORDER (0 = front left)")
    p.add_argument("--deg", type=int, default=40)
    p.add_argument("--seconds", type=float, default=1.0)
    p.add_argument("--csv", help="save the trace here")
    a = p.parse_args()
    changes = parse_set(a.set)
    ms = min(2000, int(a.seconds * 2000) + 100)
    code = ROBOT_CODE % {"changes": json.dumps(changes), "leg": a.leg, "deg": a.deg,
                         "seconds": a.seconds, "ms": ms}
    http(a.host, "GET", "/api/log")  # drain
    http(a.host, "POST", "/api/run", code.encode())
    deadline = time.time() + 2 * a.seconds + 15
    log = b""
    while b"TRACE_DONE" not in log and time.time() < deadline:
        time.sleep(0.5)
        log += http(a.host, "GET", "/api/log")
    if b"TRACE_DONE" not in log:
        sys.exit("robot did not finish: %s" % log.decode(errors="replace")[-400:])
    csv = http(a.host, "GET", "/api/record/motor_trace").decode()
    http(a.host, "DELETE", "/api/record/motor_trace")
    rows = [tuple(int(x) for x in line.split(",")) for line in csv.splitlines()[1:] if line]
    if a.csv:
        with open(a.csv, "w") as f:
            f.write(csv)
    m = metrics(rows)
    print(" ".join("%s=%s" % kv for kv in m.items()), "set=%s" % (changes or "defaults"))


if __name__ == "__main__":
    main()
