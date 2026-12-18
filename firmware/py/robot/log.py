"""Console output capture: everything printed is also kept here for the web app.

start() attaches a tap to the console; drain() returns the output since the last call (at
most MAX bytes, the oldest dropped first).
"""
import io
import os

MAX = 8 * 1024


class _Tap(io.IOBase):
    def __init__(self):
        self.buf = bytearray()

    def write(self, data):
        self.buf.extend(data)
        if len(self.buf) > MAX:
            self.buf = self.buf[-MAX:]
        return len(data)

    def readinto(self, buf):
        return None

    def ioctl(self, req, arg):
        return 0


_tap = _Tap()


def start():
    os.dupterm(_tap)


def drain():
    data, _tap.buf = _tap.buf, bytearray()
    return bytes(data).decode("utf-8", "replace")
