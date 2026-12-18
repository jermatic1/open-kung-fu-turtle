"""Hardware-in-the-loop checks against a running robot over HTTP only.

Usage: python3 -I firmware/scripts/hil.py <host>

The robot must be standing on the floor with room to walk; it will move. Prints a PASS/FAIL
table and exits 1 if any check fails. The raw /api/log text is saved to /tmp/hil-log.txt.
"""
import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.request

LOG_FILE = "/tmp/hil-log.txt"
HTTP_TIMEOUT = 5
UNREACHABLE_S = 60
ANGLE_TOL = 8
GYRO_SAMPLES = 40  # every 50 ms; 250 ms spacing aliases with the 1 s trot period

# Final keyframe pose of each "hold" action (robot.actions), degrees in legs.ORDER.
STAND = [0, 0, 0, 0]
SIT = [0, 0, 0, 0]  # sitting upright: rear legs flat on the floor, body vertical
FINAL_POSE = {"sit": SIT}
FINAL_POSE.update((n, STAND) for n in ("stand", "wave", "shake_hands", "stretch", "wiggle",
                                       "dance", "twist", "bounce", "shiver", "spin", "kick",
                                       "pee", "headstand"))
COAST_ACTIONS = ("lie_down", "faint", "sleep")  # stunts (flip etc.) are skipped
RECORD_HEADER = "t_ms,ax,ay,az,gx,gy,gz,roll,pitch,touch0,touch1,light,ex,ey,ez,dead,busy,led"


class Unreachable(Exception):
    pass


class Robot:
    def __init__(self, host):
        self.base = "http://%s" % host
        self.last_ok = time.monotonic()
        self.log = []
        self.opener = urllib.request.build_opener(_NoRedirect)

    def request(self, method, path, body=None, headers=None, raw=False):
        """(status, headers, body bytes). JSON-encodes dict/list bodies."""
        headers = dict(headers or {})
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        elif isinstance(body, str):
            body = body.encode()
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=headers)
        while True:
            try:
                with self.opener.open(req, timeout=HTTP_TIMEOUT) as r:
                    res = r.status, r.headers, r.read()
            except urllib.error.HTTPError as e:
                res = e.code, e.headers, e.read()
            except (OSError, urllib.error.URLError) as e:
                if time.monotonic() - self.last_ok > UNREACHABLE_S:
                    raise Unreachable("no answer for %d s (%s)" % (UNREACHABLE_S, e))
                time.sleep(1)
                continue
            self.last_ok = time.monotonic()
            return res

    def get(self, path):
        code, _, data = self.request("GET", path)
        return code, json.loads(data) if data else None

    def post(self, path, body=None):
        code, _, data = self.request("POST", path, body if body is not None else {})
        return code, json.loads(data) if data else None

    def status(self):
        return self.get("/api/status")[1]

    def drain_log(self):
        text = self.request("GET", "/api/log")[2].decode("utf-8", "replace")
        if text:
            self.log.append(text)
        return text

    def run(self, code, tag, timeout=8):
        """Run code that prints `tag value...`; returns the text after the tag."""
        deadline = time.monotonic() + timeout
        while self.request("POST", "/api/run", code)[0] == 503:
            if time.monotonic() > deadline:
                raise TimeoutError("code runner stayed busy")
            time.sleep(0.3)
        seen = ""
        while time.monotonic() < deadline:
            time.sleep(0.4)
            seen += self.drain_log()
            m = re.search(r"^%s (.*)$" % re.escape(tag), seen, re.M)
            if m:
                return m.group(1).strip()
        raise TimeoutError("no %s output (log: %r)" % (tag, seen[-200:]))

    def angles(self):
        out = self.run("from robot import legs\nprint('HILANG', legs.angles())", "HILANG")
        return eval(out, {"None": None})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def wait_idle(robot, timeout):
    """Poll until mover and action are idle; (ok, last status, seconds taken)."""
    t0 = time.monotonic()
    st = None
    while time.monotonic() - t0 < timeout:
        time.sleep(0.3)
        st = robot.status()
        if not st["mover"]["busy"] and not st["actions_busy"]:
            return True, st, time.monotonic() - t0
    return False, st, time.monotonic() - t0


def play(robot, name, seconds):
    code, res = robot.post("/api/action", {"name": name})
    if code != 200:
        return False, "POST %s -> %d %s" % (name, code, res), None
    ok, st, took = wait_idle(robot, seconds + 4)
    fault = st and st["mover"]["fault"]
    if not ok:
        return False, "%s still busy after %.1fs" % (name, took), st
    if fault is not None:
        return False, "%s fault %s" % (name, fault), st
    return True, "%.1fs" % took, st


def fmt_angles(a):
    return "[" + ",".join("-" if v is None else "%.0f" % v for v in a) + "]"


# --- checks: each returns (ok, details) ---

def check_status(robot):
    st = robot.status()
    keys = ("name", "version", "battery_mv", "wifi", "mover", "imu", "companion", "actions_busy")
    missing = [k for k in keys if k not in st]
    ok = not missing and st["imu"]["running"] is True
    return ok, "missing=%s imu.running=%s batt=%smV ver=%s" % (
        missing, st.get("imu", {}).get("running"), st.get("battery_mv"), st.get("version"))


def check_web(robot):
    fails, notes = [], []

    def expect(cond, msg):
        (notes if cond else fails).append(msg)

    code, h, _ = robot.request("GET", "/")
    expect(code in (301, 302, 303, 307, 308) and h.get("Location", "").endswith("/drive"),
           "/ %d->%s" % (code, h.get("Location")))
    code, h, body = robot.request("GET", "/drive", headers={"Accept-Encoding": "gzip"})
    gz = h.get("Content-Encoding") == "gzip"
    html = gzip.decompress(body) if gz else body
    expect(code == 200 and h.get("Content-Type", "").startswith("text/html")
           and h.get("Cache-Control") == "no-cache" and gz and b"<html" in html.lower(),
           "/drive %d %s cc=%s gz=%s" % (code, h.get("Content-Type"), h.get("Cache-Control"), gz))
    code, h, _ = robot.request("GET", "/drive")
    if h.get("Content-Encoding") == "gzip":
        notes.append("gzip sent without Accept-Encoding")
    m = re.search(rb'(/_app/immutable/[^"\'\s>]+)', html)
    if m:
        asset = m.group(1).decode()
        code, h, _ = robot.request("GET", asset, headers={"Accept-Encoding": "gzip"})
        expect(code == 200 and "immutable" in h.get("Cache-Control", ""),
               "%s %d cc=%s" % (asset.rsplit("/", 1)[-1], code, h.get("Cache-Control")))
    else:
        fails.append("no /_app/immutable/ asset in index.html")
    code = robot.request("GET", "/missing.js")[0]
    expect(code == 404, "/missing.js %d" % code)
    code = robot.request("GET", "/api/nope")[0]
    expect(code == 404, "/api/nope %d" % code)
    code, h, body = robot.request("GET", "/some/route", headers={"Accept-Encoding": "gzip"})
    page = gzip.decompress(body) if h.get("Content-Encoding") == "gzip" else body
    expect(code == 200 and page == html, "/some/route %d same_index=%s" % (code, page == html))
    return not fails, "; ".join(fails + notes) if fails else "; ".join(notes)


def check_actions(robot, results):
    code, catalog = robot.get("/api/actions")
    all_ok = code == 200 and bool(catalog)
    for a in catalog:
        name = a["name"]
        if a.get("stunt"):
            continue
        ok, info, _ = play(robot, name, a["seconds"])
        detail = info
        if ok:
            time.sleep(0.3)
            ang = robot.angles()
            if name in FINAL_POSE:
                if None in ang:
                    ok, detail = False, "%s invalid pot %s" % (info, fmt_angles(ang))
                else:
                    err = max(abs(m - t) for m, t in zip(ang, FINAL_POSE[name]))
                    ok = err <= ANGLE_TOL
                    detail = "%s maxerr=%.1f %s" % (info, err, fmt_angles(ang))
            else:
                detail = "%s coast %s" % (info, fmt_angles(ang))
        results.append(("action:" + name, ok, detail))
        all_ok = all_ok and ok
        time.sleep(1)
        if name in COAST_ACTIONS:
            ok2, info2, _ = play(robot, "stand", 1.0)
            if not ok2:
                results.append(("action:%s->stand" % name, False, info2))
                all_ok = False
            time.sleep(1)
    return all_ok


def drive_for(robot, x, y, seconds, expect_program="walk"):
    """Resend drive every 0.2 s; returns list of mover programs seen in the replies."""
    progs = []
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        code, res = robot.post("/api/drive", {"x": x, "y": y})
        progs.append(res.get("program") if code == 200 else "HTTP%d" % code)
        time.sleep(0.2)
    return progs


def deadman(robot, limit=1.6):
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit + 1.0:
        st = robot.status()["mover"]
        if st["program"] == "hold":
            return time.monotonic() - t0, st["fault"]
        time.sleep(0.1)
    return None, robot.status()["mover"]["fault"]


GYRO_CODE = """from robot import _hw
import time
s = []
y0 = _hw.imu_status()['y']
for i in range(%d):
    s.append(_hw.imu_status()['gz'])
    time.sleep_ms(50)
dy = (_hw.imu_status()['y'] - y0 + 180) %% 360 - 180
print('HILGZ', sum(s) / len(s), min(s), max(s), dy)
""" % GYRO_SAMPLES


def turn(robot, x):
    """Mean gz and yaw change over 2 s of steady turning (after the glide to stand and ramp)."""
    drive_for(robot, x, 0, 1.4)
    code = robot.request("POST", "/api/run", GYRO_CODE)[0]
    if code != 200:
        raise RuntimeError("run refused %d" % code)
    progs = drive_for(robot, x, 0, 2.2)
    out = robot.run("print('HILNOP')", "HILGZ", timeout=6)
    mean, lo, hi, dyaw = (float(v) for v in out.split())
    return mean, lo, hi, dyaw


def check_drive(robot):
    fails, notes = [], []
    for label, y in (("fwd", 0.6), ("back", -0.6)):
        progs = drive_for(robot, 0, y, 2.0)
        st = robot.status()["mover"]
        walking = st["program"] == "walk" and all(p in ("walk", "frames") for p in progs)
        took, fault = deadman(robot)
        ok = walking and took is not None and took <= 1.6 and fault is None
        (notes if ok else fails).append("%s prog=%s stop->hold %s fault=%s" % (
            label, st["program"], "%.2fs" % took if took is not None else "never", fault))
        if set(progs) - {"walk"}:
            notes.append("%s replies %s" % (label, sorted(set(progs))))
        time.sleep(1)
    right, rlo, rhi, rdy = turn(robot, 0.8)
    robot.post("/api/drive", {"x": 0, "y": 0})
    time.sleep(1.5)
    left, llo, lhi, ldy = turn(robot, -0.8)
    robot.post("/api/drive", {"x": 0, "y": 0})
    time.sleep(1.5)
    sign = lambda v: "+" if v > 0 else "-"
    opposite = right * left < 0
    (notes if opposite else fails).append(
        "gz right=%+.1f [%+.0f..%+.0f] yaw%+.0f, left=%+.1f [%+.0f..%+.0f] yaw%+.0f (right is %s)"
        % (right, rlo, rhi, rdy, left, llo, lhi, ldy, sign(right)))
    ok, info, _ = play(robot, "stand", 1.0)
    if not ok:
        fails.append("stand: " + info)
    return not fails, "; ".join(fails + notes)


def check_stop_guard(robot):
    robot.post("/api/stop")
    _, first = robot.post("/api/drive", {"x": 0, "y": 0.5})
    time.sleep(1.2)
    _, second = robot.post("/api/drive", {"x": 0, "y": 0.5})
    robot.post("/api/drive", {"x": 0, "y": 0})
    time.sleep(1)
    ok_stand, info, _ = play(robot, "stand", 1.0)
    ok = first.get("ignored") is True and not second.get("ignored") and ok_stand
    return ok, "first.ignored=%s later.ignored=%s later.program=%s stand=%s" % (
        first.get("ignored"), second.get("ignored"), second.get("program"), info)


def check_calibrate(robot):
    code, res = robot.post("/api/imu/calibrate")
    time.sleep(1)
    imu = robot.status()["imu"]
    r, p = imu["roll"], imu["pitch"]
    ok = code == 200 and r is not None and abs(r) <= 3 and abs(p) <= 3
    return ok, "HTTP %d reply=%s roll=%.2f pitch=%.2f" % (code, res, r or 0, p or 0)


def check_record(robot):
    code, res = robot.post("/api/record", {"name": "hil", "seconds": 3})
    if code != 200:
        return False, "start %d %s" % (code, res)
    _, rs = robot.get("/api/record/status")
    running = rs.get("running") is True
    time.sleep(4.5)
    code, _, body = robot.request("GET", "/api/record/hil")
    lines = body.decode().strip().splitlines() if code == 200 else []
    header = lines[0] if lines else None
    t = [int(l.split(",", 1)[0]) for l in lines[1:]]
    gaps = [b - a for a, b in zip(t, t[1:])]
    monotonic = all(g > 0 for g in gaps)
    max_gap = max(gaps) if gaps else None
    where = [i + 1 for i, g in enumerate(gaps) if g >= 40]
    dcode = robot.request("DELETE", "/api/record/hil")[0]
    _, listing = robot.get("/api/record")
    gone = all(f["name"] != "hil" for f in listing)
    ok = (running and code == 200 and header == RECORD_HEADER and len(t) >= 120 and monotonic
          and max_gap is not None and max_gap < 150 and dcode == 200 and gone)
    return ok, "running=%s header_ok=%s rows=%d monotonic=%s max_gap=%sms gaps>=40ms after rows %s delete=%d gone=%s" % (
        running, header == RECORD_HEADER, len(t), monotonic, max_gap, where, dcode, gone)


def check_companion_settings(robot):
    _, r1 = robot.post("/api/companion", {"sounds": False})
    _, g1 = robot.get("/api/companion")
    _, r2 = robot.post("/api/companion", {"sounds": True})
    _, g2 = robot.get("/api/companion")
    s = lambda d: (d or {}).get("settings", {}).get("sounds")
    ok = s(r1) is False and s(g1) is False and s(r2) is True and s(g2) is True
    return ok, "off: reply=%s get=%s; on: reply=%s get=%s enabled=%s" % (
        s(r1), s(g1), s(r2), s(g2), (g2 or {}).get("settings", {}).get("enabled"))


def heap(robot):
    return int(robot.run("import gc\ngc.collect()\nprint('HILHEAP', gc.mem_free())", "HILHEAP"))


def check_soak(robot, seconds=90, every=5):
    robot.post("/api/companion", {"enabled": True})
    seq, faults = [], []
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        st = robot.status()
        c, m = st["companion"], st["mover"]
        seq.append("%s/%s/%s" % (c.get("last_event"), c.get("mood"), m.get("program")))
        if m.get("fault") is not None:
            faults.append(m["fault"])
        time.sleep(every)
    robot.drain_log()
    bad = [l for l in "".join(robot.log).splitlines()
           if ("Traceback" in l or "Error" in l)]
    compact = []
    for s in seq:
        if not compact or compact[-1][0] != s:
            compact.append([s, 1])
        else:
            compact[-1][1] += 1
    seq_txt = ", ".join("%s x%d" % (s, n) if n > 1 else s for s, n in compact)
    ok = not faults and not bad
    return ok, "seq=[%s] faults=%s log_errors=%s" % (seq_txt, faults, bad)


def main():
    if len(sys.argv) != 2:
        print("usage: hil.py <host>")
        return 2
    robot = Robot(sys.argv[1])
    results = []

    def step(name, fn, *args):
        t0 = time.monotonic()
        try:
            ok, detail = fn(*args)
        except Unreachable:
            raise
        except Exception as e:
            ok, detail = False, "%s: %s" % (type(e).__name__, e)
        results.append((name, ok, detail + " (%.0fs)" % (time.monotonic() - t0)))
        print("%-4s %s" % ("PASS" if ok else "FAIL", name), flush=True)

    aborted = None
    try:
        robot.drain_log()
        robot.post("/api/companion", {"enabled": False})
        heap0 = heap(robot)
        step("status", check_status, robot)
        step("web", check_web, robot)
        step("actions", lambda: (check_actions(robot, results), "see action:* rows"))
        step("drive", check_drive, robot)
        step("stop_guard", check_stop_guard, robot)
        step("calibrate", check_calibrate, robot)
        step("record", check_record, robot)
        step("companion_settings", check_companion_settings, robot)
        step("soak", check_soak, robot)
        heap1 = heap(robot)
        results.append(("heap", True, "start=%d end=%d delta=%+d" % (heap0, heap1, heap1 - heap0)))
    except Unreachable as e:
        aborted = str(e)
    finally:
        try:
            if aborted is None:
                robot.drain_log()
                robot.post("/api/companion", {"enabled": True})
        except Unreachable as e:
            aborted = str(e)
        with open(LOG_FILE, "w") as f:
            f.write("".join(robot.log))

    print()
    for name, ok, detail in results:
        print("%-4s %-22s %s" % ("PASS" if ok else "FAIL", name, detail))
    if aborted:
        print("ABORTED: robot unreachable: %s" % aborted)
    print("log: %s" % LOG_FILE)
    return 1 if aborted or not all(ok for _, ok, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
