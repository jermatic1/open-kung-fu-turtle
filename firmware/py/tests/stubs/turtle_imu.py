def start():
    pass


def stop():
    pass


def status():
    return {"ax": 0.01, "ay": -0.02, "az": 1.0, "gx": 0.5, "gy": -0.5, "gz": 0.0,
            "r": 1.0, "p": 2.0, "y": 3.0, "ex": 0.003, "ey": -0.004, "ez": 0.005, "dead": "x"}


def set_heading(deg):
    pass


def accel():
    return (0, 0, 1)


def gyro():
    return (0, 0, 0)


def values():
    return ()


_cal = [(0.0, 0.0, 0.0), (1.0, 1.0, 1.0)]


def cal(offset=None, scale=None):
    if any(v is not None and len(v) != 3 for v in (offset, scale)):
        raise ValueError("need 3 values")
    if offset is not None:
        _cal[0] = tuple(offset)
    if scale is not None:
        _cal[1] = tuple(scale)
    return tuple(_cal)


offsets = [(0.0, 0.0, 0.0), (0.0, 0.0, 0.0)]


def offset():
    return tuple(offsets)


def clear_offset():
    pass
