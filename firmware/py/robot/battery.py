"""Battery voltage and USB sense.

The raw -> mV table (adc.raw_to_mv) reads high on some robots. calibrate() stores the
divider ratio in /motor_cfg.json ("battery_ratio"), after which val() uses the chip's
eFuse-calibrated pin voltage instead.
"""
from machine import Pin

from . import _hw, adc

USB_PIN = 38
_usb = None


def raw():
    return adc.sample(adc.BATTERY)


def pin_mv():
    """Calibrated voltage at the sense pin, or None if the chip has no ADC calibration."""
    if _hw.motor_aux_mv()[adc.BATTERY] is None:
        return None
    return adc.sample(adc.BATTERY, read=_hw.motor_aux_mv)


def val():
    ratio = _hw.load_motor_cfg().get("battery_ratio")
    mv = pin_mv() if ratio else None
    if mv is None:
        return adc.raw_to_mv(raw())
    return int(mv * ratio)


def calibrate(battery_mv):
    """Save the divider ratio from a known battery voltage (e.g. 4200 when fully charged)."""
    mv = pin_mv()
    if not mv:
        raise RuntimeError("no calibrated ADC reading")
    ratio = battery_mv / mv
    _hw.save_motor_cfg(battery_ratio=ratio)
    return ratio


def usb():
    global _usb
    if _usb is None:
        _usb = Pin(USB_PIN, Pin.IN, Pin.PULL_UP)
    return 1 - _usb.value()
