"""ADC helpers: trimmed-mean sampling and the battery raw -> mV table."""
from . import _hw

BATTERY, RAIL, LIGHT = 0, 1, 2
BATTERY_RAW = (0, 1483, 1548, 1615, 1677, 1747, 1806, 1875, 1917, 2004, 2073, 2124, 2204, 2265, 2327, 2387)
BATTERY_MV = (0, 3000, 3100, 3200, 3300, 3400, 3500, 3600, 3700, 3800, 3900, 4000, 4100, 4200, 4300, 4400)


def trimmed_mean(samples):
    s = sorted(samples)[1:-1]
    return sum(s) // len(s)


def sample(index, count=5, gap_ms=10, read=None):
    values = []
    for i in range(count):
        if i:
            _hw.sleep_ms(gap_ms)
        values.append((read or _hw.motor_aux)()[index])
    return trimmed_mean(values)


def raw_to_mv(raw):
    i = 1
    while i < len(BATTERY_RAW) - 1 and BATTERY_RAW[i] < raw:
        i += 1
    x0, x1 = BATTERY_RAW[i - 1], BATTERY_RAW[i]
    y0, y1 = BATTERY_MV[i - 1], BATTERY_MV[i]
    mv = int((y1 - y0) * (raw - x0) / (x1 - x0)) + y0
    return max(BATTERY_MV[0], min(BATTERY_MV[-1], mv))


def battery():
    from . import battery

    return battery.val()
