"""Companion settings, saved as JSON in /companion.json.

Every key is a bool toggle defaulting to True: `enabled` turns the whole companion on or off,
`voice` turns voice commands on or off, the others turn off one group of reactions or behaviours.
"""
import json

PATH = "/companion.json"
DEFAULTS = {
    "enabled": True,
    "touch": True,
    "imu": True,
    "light": True,
    "idle_motion": True,
    "sounds": True,
    "walking": True,
    "voice": True,
    "doze": True,
}


def _load():
    try:
        with open(PATH) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except OSError:
        return {}
    except ValueError as e:
        print("companion.json ignored:", e)
        return {}


def get():
    """All settings: saved values over the defaults (unknown or non-bool entries ignored)."""
    out = dict(DEFAULTS)
    for k, v in _load().items():
        if k in DEFAULTS and isinstance(v, bool):
            out[k] = v
    return out


def set(**changes):
    """Change and save some settings; ValueError for an unknown key or a non-bool value."""
    for k, v in changes.items():
        if k not in DEFAULTS:
            raise ValueError("unknown setting: %s" % k)
        if not isinstance(v, bool):
            raise ValueError("%s must be true or false" % k)
    cfg = get()
    cfg.update(changes)
    with open(PATH, "w") as f:
        json.dump(cfg, f)
    return cfg
