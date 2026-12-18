calls = []


def init():
    calls.append(("init",))


def set(*words):
    calls.append(("set",) + words)


def set_target(ch, pv):
    calls.append(("set_target", ch, pv))


def coast(ch):
    calls.append(("coast", ch))


tuning = {
    "max_level": 40, "deadband": 10, "hysteresis": 4, "gain": 100, "watchdog": 0, "invert": 0,
    "kp": 0.5, "ki": 0.002, "kff": 0.012, "min_level": 8, "ramp": 1,
}


def tune(**kw):
    for k, v in kw.items():
        if k not in tuning:
            raise ValueError(k)
        tuning[k] = v
    if kw:
        calls.append(("tune",) + tuple(sorted(kw.items())))
    return dict(tuning)


fault_flags = [False] * 4
fb = [0] * 4


def faults():
    return tuple(fault_flags)


def clear_fault(ch):
    fault_flags[ch] = False
    calls.append(("clear_fault", ch))


def feedback():
    return tuple(fb)


def brake(ch):
    calls.append(("brake", ch))


aux_samples = []


def aux():
    return aux_samples.pop(0)


def aux_mv():
    return aux_samples.pop(0)


def trace(ch, ms):
    pass


def trace_data():
    return b""
