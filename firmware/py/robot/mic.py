"""PDM microphone capture to WAV, for checking the mic and its settings."""
import struct

from robot import _hw

RATE = 16000
MAX_SECONDS = 5
OPTIONS = ("dsr", "clk_inv", "right")
_HEADER = 44


def wav_header(data_bytes, rate=RATE):
    """44-byte header for 16-bit mono PCM."""
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + data_bytes, b"WAVE", b"fmt ", 16, 1, 1,
                       rate, rate * 2, 2, 16, b"data", data_bytes)


def record(seconds, **opts):
    """Capture `seconds` of audio and return it as WAV bytes; opts are OPTIONS for turtle_mic.start."""
    size = int(seconds * RATE) * 2
    buf = bytearray(_HEADER + size)
    view = memoryview(buf)
    _hw.mic_start(rate=RATE, **opts)
    try:
        got = 0
        while got < size:
            n = _hw.mic_readinto(view[_HEADER + got:])
            if not n:
                raise OSError("mic read timed out")
            got += n
    finally:
        _hw.mic_stop()
    buf[:_HEADER] = wav_header(size)
    return bytes(buf)
