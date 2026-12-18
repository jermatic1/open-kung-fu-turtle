import json

from . import _hw


CAL_FILE = "/imu_cal.json"
LATCH_MS = 1500  # the dead accel axis latches 1 s after start; offsets need it latched
MAX_OFFSET_G = 0.3

_running = False


def _load_cal():
    try:
        with open(CAL_FILE) as f:
            d = json.load(f)
        _hw.imu_cal(tuple(d["offset"]), tuple(d["scale"]))
    except OSError:
        pass
    except Exception as e:
        print("imu_cal.json ignored:", e)


def save_cal(offset, scale):
    """Apply and persist per-axis chip-frame accel cal: corrected = (raw - offset) / scale."""
    offset, scale = tuple(offset), tuple(scale)
    _hw.imu_cal(offset, scale)
    with open(CAL_FILE, "w") as f:
        json.dump({"offset": offset, "scale": scale}, f)


def start_rpy():
    global _running
    _load_cal()
    _hw.imu_start()
    _running = True


def stop():
    global _running
    _hw.imu_stop()
    _running = False


def running():
    """True once start_rpy() has run (and stop() has not)."""
    return _running


def tilt():
    """(roll, pitch) in degrees, or None while the IMU is off."""
    if not _running:
        return None
    s = _hw.imu_status()
    return s["r"], s["p"]


def calibrate(settle_ms=500):
    """Robot flat and still: fold the measured accel offset into the saved cal (scale kept).

    Starts the IMU if needed. Raises ValueError if an axis is off by more than MAX_OFFSET_G
    (not flat, or the dead axis has not latched). Returns tilt() after settle_ms.
    """
    if not _running:
        start_rpy()
        _hw.sleep_ms(LATCH_MS)
    accel = _hw.imu_offset()[0]
    _hw.imu_clear_offset()
    if max(abs(a) for a in accel) > MAX_OFFSET_G:
        raise ValueError("not flat: accel offset %s g" % (tuple(round(a, 2) for a in accel),))
    off, scale = _hw.imu_cal()
    save_cal([o + a * s for o, a, s in zip(off, accel, scale)], scale)
    _hw.sleep_ms(settle_ms)
    return tilt()


def status():
    return _hw.imu_status()


def set_heading(deg):
    _hw.imu_set_heading(deg)


def rpy():
    s = _hw.imu_status()
    return s["r"], s["p"], s["y"]


def accel():
    return _hw.imu_accel()


def gyro():
    return _hw.imu_gyro()


def values():
    return _hw.imu_values()
