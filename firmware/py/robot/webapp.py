"""The robot's web API and network startup.

GET  /api/status         name, version, battery (mV, charging, ok/low/empty), Wi-Fi state (incl. the latest join attempt), voice
GET  /api/wifi/scan      visible networks, strongest first
POST /api/wifi/join      {"ssid", "key"}; follow the result in /api/status wifi.join
POST /api/wifi/forget    forget the home network
POST /api/wifi/hotspot   {"ssid"?, "key"?} ("" resets the name / makes the hotspot open)
POST /api/run            Python source, run in the REPL's namespace on the code thread
POST /api/stop           interrupt running code and let the legs go limp
POST /api/sleep          power off until the belly pad is touched (on battery only)
GET  /api/log            console output since the last call (plain text)
POST /api/drive          {"x": turn -1..1 (+ right), "y": speed -1..1}; resend within the dead-man
                         timeout; ignored for STOP_GUARD_S after a stop ("ignored": true)
GET  /api/actions        [{"name", "label", "seconds"}] in display order
POST /api/action         {"name"}: start an action (robot.actions)
GET  /api/sensors        latest raw sensor sample, detector state and thresholds (live view)
POST /api/imu/calibrate  robot flat: store the accel offset; returns {"roll", "pitch"}
GET  /api/record         saved sensor recordings [{"name", "bytes"}]
POST /api/record         {"name", "seconds"}: start recording (robot.record)
GET  /api/record/status  {"running", "name", "elapsed_ms"}
GET|DELETE /api/record/<name>   the CSV, or delete it
POST /api/mic            {"seconds"?, "dsr"?, "clk_inv"?, "right"?}: record the mic, returns a WAV

There is no authentication: anything that can reach the robot can run code on it.
"""
import __main__

import _thread
import sys
import time

import turtle_sys

import robot
from robot import (actions, battery, companion, legs, log, mic, motion, mover, portal, power,
                   record, settings, udp, voice, web, wifi)

_state = {"running": False, "error": None}
_queue = []
QUEUE_MAX = 8
RUNNER_STACK = 16 * 1024  # internal RAM; a deep recursion raises RuntimeError, not a crash
DRIVE_AMP = 25
DEAD_ZONE = 0.05
STOP_GUARD_S = 1.0
_stopped_ms = None


def _runner():
    """The code thread: runs queued code one at a time, so timers and the REPL keep going."""
    turtle_sys.target()
    while True:
        try:
            if not _queue:
                time.sleep_ms(20)
                continue
            code = _queue.pop(0)
            _state["running"] = True
            _state["error"] = None
            try:
                exec(code, __main__.__dict__)
            except BaseException as e:  # includes the KeyboardInterrupt from stop_code()
                _state["error"] = "%s: %s" % (type(e).__name__, e)
                if not isinstance(e, KeyboardInterrupt):
                    sys.print_exception(e)
            finally:
                _state["running"] = False
        except KeyboardInterrupt:  # a stop that arrived between runs
            pass


def run_code(code, queue=False):
    """Run code on the code thread; False if code is already running (unless queue) or the
    queue is full. Queued code runs once the current code finishes."""
    busy = _state["running"] or _queue
    if (busy and not queue) or len(_queue) >= QUEUE_MAX:
        return False
    _queue.append(code)
    return True


def stop_code():
    """Drop queued code, interrupt running code and let the legs go limp."""
    global _stopped_ms
    _stopped_ms = time.ticks_ms()
    del _queue[:]
    if _state["running"]:
        turtle_sys.interrupt()
    legs.coast()


app = web.app


@app.get("/api/status")
def status(req):
    return {
        "name": wifi.name(), "version": robot.version(), "battery_mv": battery.val(),
        "charging": bool(battery.usb()), "battery": power.state(), "wifi": wifi.status(),
        "running": _state["running"], "error": _state["error"],
        "mover": mover.status(), "imu": imu_status(), "actions_busy": actions.busy(),
        "companion": companion.status(), "voice": voice.status(),
    }


def imu_status():
    t = motion.tilt()
    return {"running": t is not None, "roll": t and t[0], "pitch": t and t[1]}


def _clamp(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("x and y must be numbers")
    return max(-1.0, min(1.0, float(v)))


def _stop_guarded():
    t = _stopped_ms
    return t is not None and time.ticks_diff(time.ticks_ms(), t) < STOP_GUARD_S * 1000


def _arcade(x, y):
    """Joystick to (left, right) amplitudes; positive x turns right (left side faster)."""
    if max(abs(x), abs(y)) < DEAD_ZONE:
        return 0, 0
    return (max(-1.0, min(1.0, y + x)) * DRIVE_AMP, max(-1.0, min(1.0, y - x)) * DRIVE_AMP)


@app.post("/api/drive")
def drive(req):
    args = req.json or {}
    try:
        x, y = _clamp(args.get("x", 0)), _clamp(args.get("y", 0))
    except ValueError as e:
        return {"error": str(e)}, 400
    if _stop_guarded():
        st = dict(mover.status())
        st["ignored"] = True
        return st
    left, right = _arcade(x, y)
    try:
        if not mover.drive(left, right):
            return {"error": "refused"}, 409
    except ValueError as e:
        return {"error": str(e)}, 409
    return mover.status()


@app.get("/api/actions")
def get_actions(req):
    return actions.catalog()


@app.post("/api/action")
def action(req):
    name = (req.json or {}).get("name")
    if name not in actions.ACTIONS:
        return {"error": "unknown action"}, 404
    try:
        seconds = actions.play(name)
    except ValueError as e:
        return {"error": str(e)}, 409
    if not seconds:
        return {"error": "refused"}, 409
    return {"name": name, "seconds": seconds}


@app.get("/api/companion")
def get_companion(req):
    return companion.status()


@app.get("/api/sensors")
def get_sensors(req):
    return companion.sensors()


@app.post("/api/companion")
def set_companion(req):
    """Change toggles, e.g. {"sounds": false}; "enabled" starts or stops the behaviour loop."""
    changes = req.json or {}
    try:
        cfg = settings.set(**changes)
    except (TypeError, ValueError) as e:
        return {"error": str(e)}, 400
    if "voice" in changes:
        voice.start() if cfg["voice"] else voice.stop()
    companion.reload_settings()
    if cfg["enabled"]:
        companion.start()
    else:
        companion.stop()
    return companion.status()


@app.post("/api/imu/calibrate")
def imu_calibrate(req):
    try:
        roll, pitch = motion.calibrate()
    except (ValueError, OSError) as e:
        return {"error": str(e)}, 409
    return {"roll": roll, "pitch": pitch}


@app.get("/api/record")
def recordings(req):
    return record.files()


@app.post("/api/record")
def start_record(req):
    args = req.json or {}
    name, seconds = args.get("name"), args.get("seconds")
    if not record.valid_name(name):
        return {"error": "name must be 1-32 of a-z 0-9 _ -"}, 400
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 1 <= seconds <= record.MAX_SECONDS:
        return {"error": "seconds must be 1..%d" % record.MAX_SECONDS}, 400
    if not record.start(name, seconds):
        return {"error": "a recording is running"}, 409
    return {"name": name, "seconds": seconds}


@app.get("/api/record/status")
def record_status(req):
    return record.status()


@app.get("/api/record/<name>")
def get_recording(req, name):
    if not record.valid_name(name) or not record.exists(name):
        return {"error": "not found"}, 404
    return web.Response.send_file(record.path(name), content_type="text/csv")


@app.delete("/api/record/<name>")
def delete_recording(req, name):
    if not record.valid_name(name):
        return {"error": "not found"}, 404
    try:
        if not record.delete(name):
            return {"error": "not found"}, 404
    except RuntimeError as e:
        return {"error": str(e)}, 409
    return {}


@app.post("/api/mic")
def record_mic(req):
    args = dict(req.json or {})
    seconds = args.pop("seconds", 3)
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds <= mic.MAX_SECONDS:
        return {"error": "seconds must be 0..%d" % mic.MAX_SECONDS}, 400
    unknown = [k for k in args if k not in mic.OPTIONS]
    if unknown:
        return {"error": "unknown options: %s" % ", ".join(unknown)}, 400
    try:
        wav = mic.record(seconds, **args)
    except (OSError, ValueError) as e:
        return {"error": str(e)}, 500
    return wav, 200, {"Content-Type": "audio/wav"}


@app.get("/api/log")
def get_log(req):
    return log.drain(), 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.get("/api/wifi/scan")
def scan(req):
    return wifi.scan()


@app.post("/api/wifi/join")
def join(req):
    args = req.json or {}
    if not args.get("ssid"):
        return {"error": "ssid required"}, 400
    wifi.join(args["ssid"], args.get("key", ""))
    return {}, 202


@app.post("/api/wifi/forget")
def forget(req):
    wifi.forget()
    return {}


@app.post("/api/wifi/hotspot")
def hotspot(req):
    args = req.json or {}
    try:
        wifi.set_hotspot(args.get("ssid"), args.get("key"))
    except ValueError as e:
        return {"error": str(e)}, 400
    return {}


@app.post("/api/run")
def run(req):
    if not run_code(req.body.decode()):
        return {"error": "busy; stop first"}, 503
    return {}


@app.post("/api/stop")
def stop(req):
    stop_code()
    return {}


def _doze_soon():
    time.sleep_ms(500)  # let the response out first
    power.doze()


@app.post("/api/sleep")
def sleep(req):
    """Power off until the belly pad is touched; 409 on USB (charger or computer)."""
    if not power.can_doze():
        return {"error": "on USB power: the robot stays awake"}, 409
    _thread.start_new_thread(_doze_soon, ())
    return {}


def start():
    """Console capture, Wi-Fi, web server, captive portal DNS and discovery."""
    log.start()
    wifi.start()
    if web.HOME:
        app.route("/")(lambda req: web.Response.redirect(web.HOME))
    else:
        app.route("/")(portal.setup)
    _thread.stack_size(RUNNER_STACK)
    _thread.start_new_thread(_runner, ())
    web.start(periodic=[(2, wifi.supervise)])
    udp.start()
