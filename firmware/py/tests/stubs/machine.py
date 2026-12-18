DEEPSLEEP_RESET = 4
PWRON_RESET = 1
TIMER_WAKE = 4
TOUCHPAD_WAKE = 5


def reset_cause():
    return PWRON_RESET


def wake_reason():
    return 0


def deepsleep(ms=None):
    raise SystemExit("deep sleep")


class RTC:
    _memory = b""

    def memory(self, data=None):
        if data is None:
            return RTC._memory
        RTC._memory = bytes(data)


class Pin:
    IN = 0
    OUT = 1
    PULL_UP = 2

    def __init__(self, num, *args, **kwargs):
        self.num = num

    def init(self, *args, **kwargs):
        pass

    def value(self):
        return 0


class Timer:
    ONE_SHOT = 0
    PERIODIC = 1
    instances = {}

    def __init__(self, ident):
        self.ident = ident
        self.active = False
        Timer.instances[ident] = self

    def init(self, period, mode, callback):
        self.period, self.mode, self.callback, self.active = period, mode, callback, True

    def deinit(self):
        self.active = False

    def fire(self):
        if self.mode == Timer.ONE_SHOT:
            self.active = False
        self.callback(self)


class ADC:
    ATTN_0DB = 0
    ATTN_11DB = 3
    samples = []

    def __init__(self, pin, atten=0):
        self.pin = pin

    def read(self):
        return ADC.samples.pop(0)


class TouchPad:
    def __init__(self, pin):
        self.pin = pin

    def read(self):
        return 100 + self.pin.num


def unique_id():
    return b"\x01\x02\x03\x04\x05\x06"
