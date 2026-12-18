"""Passive buzzer on GPIO21. Notes queue up and the shared 20 ms ticker steps through them.

Tones are square waves from an RMT channel repeating one high/low pulse pair a counted number
of times, so a note always ends by itself even if nothing steps to the next one. The motor
driver uses all eight LEDC (PWM) channels, so machine.PWM cannot drive the buzzer.
"""
import esp32
from machine import Pin

from . import _hw, _music
from ._ticker import TICK_MS, ticker

PIN = 21
GAP_MS = 5
RESOLUTION_HZ = 1000000

_queue = []
_rmt = None
_playing = False


def _sound(hz, ms):
    global _rmt
    if not hz:
        return
    if _rmt is None:
        _rmt = esp32.RMT(pin=Pin(PIN), resolution_hz=RESOLUTION_HZ, idle_level=False)
    half = max(1, min(esp32.RMT.PULSE_MAX, RESOLUTION_HZ // (2 * hz)))
    _rmt.loop_count(max(1, ms * hz // 1000))
    _rmt.write_pulses((half, half), True)


def _release():
    global _rmt
    if _rmt is not None:
        _rmt.deinit()
        _rmt = None


class _Player:
    def __init__(self):
        self.left_ms = 0

    def tick(self):
        global _playing
        self.left_ms -= TICK_MS
        if self.left_ms > 0:
            return
        if not _queue:
            _playing = False
            ticker.remove(self)
            _release()
            return
        hz, ms = _queue.pop(0)
        _sound(hz, ms)
        self.left_ms = ms


_player = _Player()


def _enqueue(events):
    global _playing
    _queue.extend(events)
    if not _playing:
        _playing = True
        _player.left_ms = 0
        ticker.add(_player)


def events(text):
    out = []
    for hz, ms in _music.parse(text):
        out.append((hz, ms))
        out.append((0, GAP_MS))
    return out


def music(text):
    _enqueue(events(text))


def freq(hz, ms=0):
    close()
    _enqueue([(hz, ms)])


def freq_wait(hz, ms):
    freq(hz, ms)
    _hw.sleep_ms(ms)


def playing():
    """True while a tune or tone is sounding or queued."""
    return _playing


def hello():
    music("g5:2 a5:2 g5:2 c5:2")


def close():
    global _playing
    del _queue[:]
    ticker.remove(_player)
    _playing = False
    _release()
