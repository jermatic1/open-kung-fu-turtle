"""Thin wrappers over the C modules; adjust names here only."""
import json
import time

import esp32
import machine
import turtle_imu
import turtle_mic
import turtle_motor
import turtle_sys
import turtle_voice

MOTOR_CFG = "/motor_cfg.json"
MOTOR_PINS = (11, 12, 17, 18, 15, 16, 13, 14)  # turtle_motor CH_PINS a/b
QUIET_PINS = MOTOR_PINS + (21, 47, 42, 45)  # plus the buzzer, the LED strip and the speaker
SPEAKER_CLOCK_PIN = 0  # held high in sleep: a clock-less amp stays silent, and high is the boot strap
TOUCH_WAKE = 1  # index in touch.val() of the belly pad that wakes the robot from deep sleep
TOUCH_WAKE_PAD = 2  # its TOUCH_PAD_NUM (GPIO 2)
TOUCH_WAKE_RISE = 0.02  # a finger lifts the reading by about 3%
_TUNE_KEYS = (
    "invert", "max_level", "deadband", "hysteresis", "gain", "watchdog", "kp", "ki", "kff", "min_level", "ramp",
)


def load_motor_cfg():
    try:
        with open(MOTOR_CFG) as f:
            return json.load(f)
    except OSError:
        return {}
    except ValueError as e:
        print("motor_cfg.json ignored:", e)
        return {}


def save_motor_cfg(**changes):
    cfg = load_motor_cfg()
    cfg.update(changes)
    with open(MOTOR_CFG, "w") as f:
        json.dump(cfg, f)
    apply_motor_cfg(cfg)
    return cfg


def apply_motor_cfg(cfg=None):
    cfg = load_motor_cfg() if cfg is None else cfg
    tune = {k: cfg[k] for k in _TUNE_KEYS if k in cfg}
    if tune:
        turtle_motor.tune(**tune)


def motor_init():
    turtle_motor.init()
    apply_motor_cfg()


def motor_set(*words):
    turtle_motor.set(*words)


def motor_aux():
    return turtle_motor.aux()


def motor_aux_mv():
    return turtle_motor.aux_mv()


def imu_start():
    turtle_imu.start()


def imu_stop():
    turtle_imu.stop()


def imu_status():
    return turtle_imu.status()


def imu_set_heading(deg):
    turtle_imu.set_heading(deg)


def imu_accel():
    return turtle_imu.accel()


def imu_gyro():
    return turtle_imu.gyro()


def imu_values():
    return turtle_imu.values()


def imu_offset():
    return turtle_imu.offset()


def imu_clear_offset():
    turtle_imu.clear_offset()


def sleep_ms(ms):
    if hasattr(time, "sleep_ms"):
        time.sleep_ms(ms)
    else:
        time.sleep(ms / 1000)


def imu_cal(offset=None, scale=None):
    return turtle_imu.cal(offset=offset, scale=scale)


def mic_start(**opts):
    turtle_mic.start(**opts)


def mic_readinto(buf, timeout_ms=1000):
    return turtle_mic.readinto(buf, timeout_ms)


def mic_stop():
    turtle_mic.stop()


def voice_init(commands):
    turtle_voice.init(commands)


def voice_deinit():
    turtle_voice.deinit()


def voice_poll():
    return turtle_voice.poll()


def voice_mute(on):
    turtle_voice.mute(on)


def voice_pause(on):
    turtle_voice.pause(on)


def voice_stats():
    return turtle_voice.stats()


def usb_connected():
    return turtle_sys.usb_connected()


def woke_from_sleep():
    return machine.reset_cause() == machine.DEEPSLEEP_RESET


def wake_reason():
    """"touch" or "timer" after a deep sleep, None after any other reset."""
    if not woke_from_sleep():
        return None
    return "touch" if machine.wake_reason() == machine.TOUCHPAD_WAKE else "timer"


def sleep_note(text=None):
    """A short note kept in RTC memory across deep sleep: set it, or read it (b"" if none)."""
    rtc = machine.RTC()
    if text is None:
        return rtc.memory()
    rtc.memory(text)


def power_off(wake_ms, touch=False):
    """Deep sleep with the motors, buzzer, LEDs and speaker held off; wakes (a full reboot) after
    wake_ms, or, with `touch`, as soon as the TOUCH_WAKE pad reads TOUCH_WAKE_RISE above its
    resting value."""
    from robot import led

    for ch in range(4):
        turtle_motor.coast(ch)
    led.off()  # the strip would keep showing its last colors
    for n in QUIET_PINS:
        machine.Pin(n, machine.Pin.OUT, value=0, hold=True)
    machine.Pin(SPEAKER_CLOCK_PIN, machine.Pin.OUT, value=1, hold=True)
    turtle_sys.deep_sleep_hold(True)
    if touch:
        from robot import touch as pads

        resting = pads.val()[TOUCH_WAKE]
        turtle_sys.touch_wake(TOUCH_WAKE_PAD, int(resting * TOUCH_WAKE_RISE))
        esp32.wake_on_touch(True)
    machine.deepsleep(wake_ms)


def release_holds():
    """Undo power_off()'s pin holds, which survive the wake-up; before the motor driver starts."""
    turtle_sys.deep_sleep_hold(False)
    for n in QUIET_PINS + (SPEAKER_CLOCK_PIN,):
        machine.Pin(n).init(hold=False)
