from machine import Pin, TouchPad

_pads = None


def val():
    global _pads
    if _pads is None:
        _pads = (TouchPad(Pin(1)), TouchPad(Pin(2)))
    return _pads[0].read(), _pads[1].read()
