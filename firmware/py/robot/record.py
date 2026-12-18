"""Sensor recording for tuning: 50 Hz rows of IMU, touch and light into /rec/<name>.csv.

Columns: see HEADER. ex, ey, ez are linear acceleration (g, gravity removed) and dead is the
reconstructed accel axis ('x', 'y', 'z') or empty. busy is 1 while robot.mover moves the legs
and led is the companion's LED brightness (0..1, 0 when it is not running), so a replay can
apply the same gating as the robot.

start() samples on its own thread and returns at once. Rows are kept in RAM (about 240 KB for
MAX_SECONDS, in PSRAM) and the file is written once at the end, because a flash write stalls
the sampler for ~100 ms; status() reports running until the file is closed.
"""
import _thread
import os
import time

from robot import _hw, adc, motion, touch

DIR = "/rec"
PERIOD_MS = 20
STACK = 12 * 1024
MAX_SECONDS = 60
HEADER = "t_ms,ax,ay,az,gx,gy,gz,roll,pitch,touch0,touch1,light,ex,ey,ez,dead,busy,led\n"
_NAME_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789_-"

_state = {"running": False, "name": None, "t0": None}


def valid_name(name):
    return isinstance(name, str) and 1 <= len(name) <= 32 and all(c in _NAME_CHARS for c in name)


def path(name):
    if not valid_name(name):
        raise ValueError("name must be 1-32 of a-z 0-9 _ -")
    return "%s/%s.csv" % (DIR, name)


def _sample(t_ms):
    """One CSV row (with newline) of the current sensor values."""
    from robot import companion, mover

    s = _hw.imu_status()
    t0, t1 = touch.val()
    light = _hw.motor_aux()[adc.LIGHT]
    return "%d,%.3f,%.3f,%.3f,%.1f,%.1f,%.1f,%.1f,%.1f,%d,%d,%d,%.3f,%.3f,%.3f,%s,%d,%.2f\n" % (
        t_ms, s["ax"], s["ay"], s["az"], s["gx"], s["gy"], s["gz"], s["r"], s["p"], t0, t1, light,
        s["ex"], s["ey"], s["ez"], s["dead"] or "", 1 if mover.busy() else 0, companion.led_level())


def _open(name):
    try:
        os.mkdir(DIR)
    except OSError:
        pass
    f = open(path(name), "w")
    f.write(HEADER)
    return f


def _run(f, seconds):
    rows = []
    t0 = _state["t0"]
    due = t0
    try:
        while True:
            t = time.ticks_diff(time.ticks_ms(), t0)
            if t >= seconds * 1000:
                break
            rows.append(_sample(t))
            due = time.ticks_add(due, PERIOD_MS)
            wait = time.ticks_diff(due, time.ticks_ms())
            if wait > 0:
                _hw.sleep_ms(wait)
        f.write("".join(rows))
    except Exception as e:
        print("record:", repr(e))
    finally:
        try:
            f.close()
        finally:
            _state["running"] = False


def start(name, seconds):
    """Record for `seconds` (1..MAX_SECONDS) in a new thread; False if one is running."""
    if not 1 <= seconds <= MAX_SECONDS:
        raise ValueError("seconds must be 1..%d" % MAX_SECONDS)
    path(name)
    if _state["running"]:
        return False
    if not motion.running():
        motion.start_rpy()
    f = _open(name)
    _state["running"], _state["name"], _state["t0"] = True, name, time.ticks_ms()
    try:
        _thread.stack_size(STACK)
        _thread.start_new_thread(_run, (f, seconds))
    except Exception:
        f.close()
        _state["running"] = False
        raise
    return True


def status():
    running = _state["running"]
    elapsed = time.ticks_diff(time.ticks_ms(), _state["t0"]) if running else None
    return {"running": running, "name": _state["name"], "elapsed_ms": elapsed}


def files():
    """[{"name", "bytes"}] of saved recordings, sorted by name."""
    try:
        names = sorted(n for n in os.listdir(DIR) if n.endswith(".csv"))
    except OSError:
        return []
    return [{"name": n[:-4], "bytes": os.stat(DIR + "/" + n)[6]} for n in names]


def exists(name):
    try:
        os.stat(path(name))
        return True
    except OSError:
        return False


def delete(name):
    """Remove a recording; False if it does not exist. Refused while it is being recorded."""
    if _state["running"] and _state["name"] == name:
        raise RuntimeError("recording in progress")
    if not exists(name):
        return False
    os.remove(path(name))
    return True
