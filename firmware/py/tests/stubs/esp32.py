"""Host stand-in for the esp32 module: an RMT that logs what it would transmit."""


class RMT:
    PULSE_MAX = 32767
    log = []

    def __init__(self, pin=None, resolution_hz=None, idle_level=False):
        RMT.log.append(("init", resolution_hz))

    def loop(self, enable):
        pass

    def loop_count(self, n):
        RMT.log.append(("loops", n))

    def write_pulses(self, durations, data=True):
        RMT.log.append(("pulses", tuple(durations)))

    def deinit(self):
        RMT.log.append(("deinit", None))


def gpio_deep_sleep_hold(enable):
    pass


def wake_on_touch(enable):
    pass
