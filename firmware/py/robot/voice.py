"""Offline voice commands: say "Hey Nova", then a command.

turtle_voice (esp-sr) reports the wake word and then a command id. A job on the shared ticker
polls it once per tick and starts the matching action or move as source "app", exactly like
a button in the web app. Recognition is muted whenever the buzzer plays, including the chirp
that acknowledges the wake word, and paused (models loaded, nothing listening) while the
companion sleeps, to save battery; handling the robot wakes both.
"""
import time

from robot import _hw, actions, buzzer, led, mover, settings
from robot._ticker import ticker

SOURCE = "app"
WAKE = 0
WALK_S = 3
WALK_AMP = 20
CHIRP = "e6:2 g6:2"
FLASH_MS = 400
FLASH_COLOR = 0x0000FF

_ACTIONS = (
    ("stand up", "stand"), ("sit down", "sit"), ("lie down", "lie_down"), ("wave", "wave"),
    ("shake hands", "shake_hands"), ("stretch", "stretch"), ("wiggle", "wiggle"),
    ("dance", "dance"), ("spin", "spin"), ("kick", "kick"), ("headstand", "headstand"),
    ("play dead", "faint"), ("go to sleep", "sleep"), ("do a flip", "flip"),
)
_WALKS = (
    ("walk forward", (WALK_AMP, WALK_AMP)), ("walk backward", (-WALK_AMP, -WALK_AMP)),
    ("turn left", (-WALK_AMP, WALK_AMP)), ("turn right", (WALK_AMP, -WALK_AMP)),
)

# Command id -> (phrase, kind, argument); ids start at 1 (0 is the wake word).
COMMANDS = {}
for _phrase, _arg in _ACTIONS:
    COMMANDS[len(COMMANDS) + 1] = (_phrase, "action", _arg)
for _phrase, _arg in _WALKS:
    COMMANDS[len(COMMANDS) + 1] = (_phrase, "walk", _arg)
COMMANDS[len(COMMANDS) + 1] = ("stop", "stop", None)


def phrases():
    """[(id, text)] as turtle_voice.init takes them."""
    return [(i, c[0]) for i, c in COMMANDS.items()]


def run(command_id):
    """Start the command; False if the mover refused. KeyError for an unknown id."""
    _, kind, arg = COMMANDS[command_id]
    if kind == "action":
        return actions.play(arg, SOURCE)
    if kind == "walk":
        return mover.walk(arg[0], arg[1], 1.0, seconds=WALK_S, source=SOURCE)
    return mover.stop(SOURCE)


def _ticks():
    return time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)


def _diff(a, b):
    return time.ticks_diff(a, b) if hasattr(time, "ticks_diff") else a - b


class Voice:
    """Ticker job. Construct with fakes in tests; `start()` below builds the real one."""

    def __init__(self, hw=_hw, buzzer=buzzer, led=led):
        self.hw, self.buzzer, self.led = hw, buzzer, led
        self.muted = False
        self.last = None
        self._flash_at = None

    def tick(self):
        self._sync_mute()
        if self._flash_at is not None and _diff(_ticks(), self._flash_at) >= FLASH_MS:
            self._flash_at = None
            self.led.off()
        event = self.hw.voice_poll()
        if event is None:
            return
        if event == WAKE:
            self._woke()
        elif event in COMMANDS:
            self.last = COMMANDS[event][0]
            try:
                run(event)
            except Exception as e:  # the ticker also drives the mover; never let a command kill it
                print("voice:", self.last, e)

    def _woke(self):
        self.last = "wake"
        self.led.on(FLASH_COLOR)
        self._flash_at = _ticks()
        if settings.get()["sounds"]:
            self.buzzer.music(CHIRP)
        self._sync_mute()

    def _sync_mute(self):
        playing = bool(self.buzzer.playing())
        if playing != self.muted:
            self.muted = playing
            self.hw.voice_mute(playing)


_job = None
_error = None
_paused = False


def start():
    """Load the models and start listening if the voice setting is on; True when listening.
    The reason it is not goes to status()["error"]."""
    global _job, _error
    if _job is not None:
        return True
    _error = None
    if not settings.get()["voice"]:
        return False
    try:
        _hw.voice_init(phrases())
    except (OSError, ValueError) as e:
        _error = str(e)
        return False
    _job = Voice()
    ticker.add(_job)
    if _paused:
        _hw.voice_pause(True)
    return True


def stop():
    global _job, _error
    if _job is not None:
        ticker.remove(_job)
        _job = None
        _hw.voice_deinit()
    _error = None


def pause(on):
    """Stop or resume listening without unloading the models (the companion's sleep)."""
    global _paused
    _paused = bool(on)
    if _job is not None:
        _hw.voice_pause(_paused)


def status():
    """{"enabled", "listening", "error", "last", ...turtle_voice.stats()} (GET /api/status voice)."""
    d = {"enabled": settings.get()["voice"], "listening": _job is not None and not _paused,
         "error": _error,
         "last": _job.last if _job else None}
    d.update(_hw.voice_stats())
    return d
