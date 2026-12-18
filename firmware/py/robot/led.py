import neopixel
from machine import Pin

COUNT = 10
_strip = None


def _pixels():
    global _strip
    if _strip is None:
        _strip = neopixel.NeoPixel(Pin(47), COUNT)
    return _strip


def _show(colors):
    strip = _pixels()
    for i in range(COUNT):
        c = int(colors[i]) if i < len(colors) else 0
        strip[i] = (c >> 16 & 255, c >> 8 & 255, c & 255)
    strip.write()


def on(color):
    if isinstance(color, (int, float)):
        _show([color])
    else:
        _show(list(color)[:COUNT])


def off():
    _show([])
