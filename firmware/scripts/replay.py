"""Replay record.py CSV recordings through robot/sense.py and print the events it detects.

    python3 -I scripts/replay.py [--set KEY=VALUE ...] [--expect EV[,EV...]] [--trace]
                                 [--walking] FILE.csv [FILE.csv ...]

Each file gets a fresh Sensors instance. --set overrides THRESH entries (e.g. touch_sign=-1),
--expect makes it a regression check (exit 1 unless exactly those events occur in order,
consecutive repeats ignored), --trace prints what the detectors see every 100 ms.
The busy and led columns set Sensors.walking and the LED level per row as on the robot
(--walking forces walking for the whole file). Recordings without the ex, ey, ez, dead, busy,
led columns still replay, with those read as 0 and None.
"""
import argparse
import csv
import importlib.util
import math
import os
import sys

SENSE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "py", "robot", "sense.py")
FLOATS = ("ax", "ay", "az", "gx", "gy", "gz", "roll", "pitch")
COLUMNS = ("t_ms",) + FLOATS + ("touch0", "touch1", "light")
OPTIONAL = ("ex", "ey", "ez", "dead", "busy", "led")
TRACE_MS = 100


def load_sense():
    """A fresh copy of robot/sense.py, loaded by path so robot/__init__ (hardware) is skipped."""
    spec = importlib.util.spec_from_file_location("replay_sense", SENSE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def number(text):
    try:
        return int(text)
    except ValueError:
        return float(text)


def parse_set(items, thresh):
    out = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or key not in thresh:
            raise SystemExit("--set %s: expected KEY=VALUE with KEY one of THRESH" % item)
        try:
            out[key] = number(value)
        except ValueError:
            raise SystemExit("--set %s: value is not a number" % item)
    return out


def samples(path, out=sys.stdout):
    """(t_ms, sample dict) per CSV row, columns matched by header name."""
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        names = reader.fieldnames or []
        missing = [c for c in COLUMNS if c not in names]
        if missing:
            raise SystemExit("%s: missing columns %s" % (path, ",".join(missing)))
        absent = [c for c in OPTIONAL if c not in names]
        if absent:
            print("  warning: no %s columns, read as 0/None" % ",".join(absent), file=out)
        for row in reader:
            s = {k: float(row[k]) for k in FLOATS}
            for k in ("ex", "ey", "ez"):
                s[k] = float(row[k]) if k in names else 0.0
            s["dead"] = row.get("dead") or None
            s["touch"] = (number(row["touch0"]), number(row["touch1"]))
            s["light"] = number(row["light"])
            s["led"] = float(row["led"]) if "led" in names else 0.0
            s["busy"] = row["busy"] == "1" if "busy" in names else None
            yield int(row["t_ms"]), s


def trace_line(sense, sensors, t, s):
    gyro = math.sqrt(s["gx"] ** 2 + s["gy"] ** 2 + s["gz"] ** 2)
    zs = []
    for pad, x in zip(sensors._pads, s["touch"]):
        zs.append("%6.1f" % pad.z(x) if pad.n else "     -")
    return "  %7.2fs lin=%.3f gyro=%6.1f az=%6.3f z=%s,%s light=%d led=%.2f busy=%d" % (
        t / 1000, sense.linear(s), gyro, s["az"], zs[0], zs[1], s["light"], s["led"],
        sensors.walking)


def replay(path, sense, walking=False, trace=False, out=sys.stdout):
    """[(t_ms, event)] of one recording; prints events (and trace) as it goes."""
    sensors = sense.Sensors()
    sensors.walking = walking
    events, next_trace = [], None
    print(path, file=out)
    for t, s in samples(path, out):
        if not walking and s["busy"] is not None:
            sensors.walking = s["busy"]
        if trace and (next_trace is None or t >= next_trace):
            print(trace_line(sense, sensors, t, s), file=out)
            next_trace = t - t % TRACE_MS + TRACE_MS
        for ev in sensors.update(s, t):
            events.append((t, ev))
            print("  %7.2fs %s" % (t / 1000, ev), file=out)
    return events


def summary(events):
    return " ".join("%s@%.1fs" % (ev, t / 1000) for t, ev in events) or "no events"


def collapse(names):
    return [n for i, n in enumerate(names) if i == 0 or names[i - 1] != n]


def main(argv=None, out=sys.stdout):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("files", nargs="+", metavar="FILE.csv")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="override a sense.THRESH entry (repeatable)")
    p.add_argument("--expect", metavar="EV[,EV...]",
                   help="fail unless exactly these events occur in this order")
    p.add_argument("--trace", action="store_true", help="print sensor values every 100 ms")
    p.add_argument("--walking", action="store_true", help="replay as if the legs were moving")
    args = p.parse_args(argv)

    sense = load_sense()
    sense.THRESH.update(parse_set(args.set, sense.THRESH))
    expect = collapse([e for e in args.expect.split(",") if e]) if args.expect is not None else None
    failed = 0
    for path in args.files:
        events = replay(path, sense, args.walking, args.trace, out)
        print("  summary: " + summary(events), file=out)
        if expect is not None:
            got = collapse([ev for _, ev in events])
            if got != expect:
                failed += 1
                print("  FAIL: expected %s, got %s" % (",".join(expect) or "nothing",
                                                       ",".join(got) or "nothing"), file=out)
    if failed:
        print("%d of %d files did not match --expect" % (failed, len(args.files)), file=out)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
