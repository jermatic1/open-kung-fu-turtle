started = None


def start(**opts):
    global started
    started = opts


def readinto(buf, timeout_ms=1000):
    n = min(len(buf), 1000)
    buf[:n] = bytes(range(256)) * (n // 256) + bytes(n % 256)
    return n


def stop():
    global started
    started = None
