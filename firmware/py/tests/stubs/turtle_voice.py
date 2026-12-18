commands = None
events = []
muted = False
state = "off"


def init(cmds):
    global commands, state
    commands, state = list(cmds), "running"


def deinit():
    global commands, state
    commands, state = None, "off"


def poll():
    return events.pop(0) if events else None


def mute(on):
    global muted
    muted = bool(on)


def pause(on):
    global state
    if state != "off":
        state = "paused" if on else "running"


def stats():
    return {"state": state, "wakes": 0, "commands": 0, "timeouts": 0, "dropped": 0,
            "feed_ms": 0, "detect_ms": 0}
