import math
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "stubs"), os.path.dirname(HERE)]

from robot import companion, power, sense, settings

STEP = 20
STILL = {"ax": 0.0, "ay": 0.0, "az": 1.0, "ex": 0.0, "ey": 0.0, "ez": 0.0, "dead": "x",
         "gx": 0.0, "gy": 0.0, "gz": 0.0, "roll": 0.0, "pitch": 0.0, "light": 500,
         "led": 0.0}
LIFT = {"ez": 0.15, "gx": 60.0, "roll": 15.0}  # held accel, rotation and tilt
IN_HAND = {"gx": 20.0}
FIXTURES = os.path.join(HERE, "fixtures")
TOUCHED = 1100


class Stream:
    """Synthetic sensor samples: STILL with overrides, touch pads at 1000 +- 2 unless pressed."""

    def __init__(self):
        self.now, self.n, self.over, self.pads = 0, 0, {}, [None, None]

    def sample(self):
        self.n += 1
        s = dict(STILL, **self.over)
        noise = 2 if self.n % 2 else -2
        s["touch"] = tuple(1000 + noise if p is None else p for p in self.pads)
        return s


class SenseTest(unittest.TestCase):
    def setUp(self):
        self.s, self.st = sense.Sensors(), Stream()
        self.assertEqual(self.feed(3000), [])

    def feed(self, ms, pads=None, **over):
        self.st.over = over
        if pads is not None:
            self.st.pads = list(pads)
        ev = []
        for _ in range(ms // STEP):
            self.st.now += STEP
            ev += self.s.update(self.st.sample(), self.st.now)
        self.st.over, self.st.pads = {}, [None, None]
        return ev

    def test_level_and_still_is_quiet(self):
        self.assertEqual(self.feed(20000), [])

    def test_debug_reports_touch_without_changing_state(self):
        self.feed(100, pads=(TOUCHED, None))
        s = dict(self.st.sample(), touch=(TOUCHED, 1000))
        before = [dict(vars(p)) for p in self.s._pads], dict(vars(self.s))
        d = self.s.debug(s, self.st.now)
        self.assertEqual(([dict(vars(p)) for p in self.s._pads], dict(vars(self.s))), before)
        a, b = d["touch"]
        self.assertTrue(a["on"])
        self.assertGreater(a["z"], sense.THRESH["touch_z"])
        self.assertFalse(b["on"])
        self.assertLess(abs(b["z"]), sense.THRESH["touch_z"])
        self.assertTrue(d["light"]["accepted"])
        self.assertTrue(d["flags"]["warm"])

    def test_lift_then_settle(self):
        self.assertEqual(self.feed(400, **LIFT), ["pickup"])
        self.assertEqual(self.feed(3000, **IN_HAND), [])
        self.assertTrue(self.s.picked_up)
        self.assertEqual(self.feed(STEP, ez=0.2) + self.feed(900), ["putdown"])

    def test_belly_touch_confirms_pickup_and_blocks_putdown(self):
        """A hand under the belly: pad on plus gyro is a pick-up without accel or tilt."""
        self.assertEqual(self.feed(200, pads=(None, TOUCHED), gx=60.0)[:1], ["pickup"])
        self.assertEqual(self.feed(3000, pads=(None, TOUCHED)), ["hold"])
        self.assertTrue(self.s.picked_up)
        self.assertEqual(self.feed(2000), [])
        self.assertEqual(self.feed(1200), ["putdown"])

    def test_flip_and_back(self):
        ev = self.feed(500, az=-1.0)
        self.assertIn("flipped", ev)
        self.assertNotIn("pickup", ev)
        self.assertIn("upright", self.feed(500))
        self.assertFalse(self.s.flipped)

    def test_short_or_level_jolt_is_not_pickup(self):
        """A pat is too short to be a lift, and a long jolt without tilt is a knock (real data)."""
        self.assertEqual(self.feed(160, ez=0.4, gx=60.0, roll=15.0) + self.feed(2000), ["bump"])
        self.assertEqual(self.feed(500, ez=0.15, gx=60.0) + self.feed(2000), [])

    def test_bump_and_shake(self):
        self.assertEqual(self.feed(STEP, ez=1.0) + self.feed(2000), ["bump"])
        ev = []
        for _ in range(3):
            ev += self.feed(STEP, ez=1.0) + self.feed(300)
        self.assertEqual(ev, ["bump", "shake"])

    def test_dead_axis_ignored_and_change_restarts_warmup(self):
        self.assertEqual(self.feed(2000, ex=1.0, gx=60.0), [])
        self.assertEqual(self.feed(1000, dead=None, ez=1.0), [])

    def test_light_hysteresis(self):
        self.assertEqual(self.feed(2000, light=350), [])
        self.assertEqual(self.feed(1400, light=250), ["dark"])
        self.assertEqual(self.feed(2000, light=300), [])
        self.assertEqual(self.feed(1400, light=400), ["bright"])

    def test_dim_room_flicker_is_not_a_light_event(self):
        """Near the floor a 40% dip is a few counts of noise; a real shadow still counts."""
        self.s = sense.Sensors()
        self.assertEqual(self.feed(3000, light=23), [])
        self.assertEqual(self.feed(1400, light=14), [])
        self.assertEqual(self.feed(1400, light=3), ["dark"])

    def test_own_led_light_ignored(self):
        """The sensor sees the LEDs breathing 0..1 (2..50 raw); only LED-off readings count."""
        self.s = sense.Sensors()
        ev = []
        for i in range(30000 // STEP):
            self.st.now += STEP
            led = 0.5 - 0.5 * math.cos(2 * math.pi * self.st.now / 3000)
            ev += self.s.update(dict(self.st.sample(), light=2 + 48 * led, led=led), self.st.now)
        self.assertEqual(ev, [])
        self.assertEqual(self.feed(3000, light=300, led=0.0), [])
        self.assertEqual(self.feed(1500, light=10, led=0.0), ["dark"])

    def test_touch_pat_hold_both(self):
        self.assertEqual(self.feed(200, pads=(TOUCHED, None)) + self.feed(200), ["pat"])
        self.assertEqual(self.feed(1500, pads=(None, TOUCHED)) + self.feed(200), ["hold"])
        self.assertEqual(self.feed(1500, pads=(TOUCHED, TOUCHED)) + self.feed(200), ["both"])

    def test_walking_suppresses_pickup_but_not_flip(self):
        self.s.walking = True
        self.assertEqual(self.feed(1000, **LIFT), [])
        self.assertIn("flipped", self.feed(500, az=-1.0))


class FakeMover:
    QUIET_S = 10

    def __init__(self):
        self.calls, self.accept, self.idle = [], True, None

    def play(self, frames, then="hold", source="app"):
        self.calls.append(("play", source))
        return self.accept

    def walk(self, left, right, period=1.0, seconds=None, source="app"):
        self.calls.append(("walk", source))
        return self.accept

    def coast(self):
        self.calls.append(("coast",))

    def busy(self):
        return getattr(self, "busy_now", False)

    def app_idle_s(self):
        return self.idle


class FakeActions:
    def __init__(self, mover):
        self.mover = mover

    def play(self, name, source="app"):
        self.mover.calls.append(("action", name, source))
        return self.mover.accept


class FakeLed:
    def __init__(self):
        self.shown = None

    def on(self, colors):
        self.shown = colors


class FakeBuzzer:
    def __init__(self):
        self.tunes = []

    def music(self, text):
        self.tunes.append(text)


class CompanionTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: os.path.exists(settings.PATH) and os.remove(settings.PATH))
        old, settings.PATH = settings.PATH, os.path.join(d, "companion.json")
        self.addCleanup(setattr, settings, "PATH", old)
        self.mover, self.led, self.buzzer, self.st = FakeMover(), FakeLed(), FakeBuzzer(), Stream()
        self.power = power.OK
        self.c = companion.Companion(read=self.st.sample, mover=self.mover,
                                     actions=FakeActions(self.mover), led=self.led,
                                     buzzer=self.buzzer, power_state=lambda: self.power,
                                     doze=self.doze, rand=lambda: 0.5)
        self.dozes, self.on_usb = 0, False
        self.run_ms(3000)

    def doze(self):
        self.dozes += 1
        return not self.on_usb

    def fall_asleep(self):
        self.c.energy = 0.0  # or the drift wakes it again at once
        self.c._fall_asleep()

    def run_ms(self, ms, pads=None, **over):
        self.st.over = over
        if pads is not None:
            self.st.pads = list(pads)
        for _ in range(ms // companion.STEP_MS):
            self.st.now += companion.STEP_MS
            self.c.step(self.st.now)
        self.st.over, self.st.pads = {}, [None, None]

    def motion(self):
        return [c for c in self.mover.calls if c[0] != "coast"]

    def test_the_landing_after_a_move_still_counts_as_moving(self):
        self.mover.busy_now = True
        self.run_ms(200)
        self.mover.busy_now = False
        self.run_ms(500)
        self.assertTrue(self.c.sensors.walking)  # the body is still rocking: no bump, no pick-up
        self.run_ms(700)
        self.assertFalse(self.c.sensors.walking)

    def test_sensors_report_has_contract_keys(self):
        old = companion._companion, companion._state["running"]
        self.addCleanup(lambda: (setattr(companion, "_companion", old[0]),
                                 companion._state.update(running=old[1])))
        companion._companion, companion._state["running"] = self.c, True
        self.run_ms(300, pads=(TOUCHED, None))
        self.run_ms(200)
        d = companion.sensors()
        self.assertEqual(set(d), {"t_ms", "imu", "touch", "light", "flags", "thresh", "events"})
        self.assertEqual(set(d["imu"]), set(companion.IMU_KEYS) | {"lin"})
        self.assertEqual([set(p) for p in d["touch"]], [{"raw", "mean", "z", "on"}] * 2)
        self.assertEqual(set(d["light"]),
                         {"raw", "led", "accepted", "smoothed", "ref", "dark"})
        self.assertEqual(set(d["flags"]), {"picked_up", "flipped", "walking", "moving", "warm"})
        self.assertEqual(set(d["thresh"]), set(companion.DEBUG_THRESH))
        self.assertEqual(d["t_ms"], self.st.now)
        self.assertEqual([e for _, e in d["events"]], ["pat"])

    def test_pickup_coasts_and_stays_still(self):
        self.run_ms(400, **LIFT)
        self.assertEqual(self.mover.calls[-1], ("coast",))
        self.mover.calls.clear()
        self.run_ms(60000, **IN_HAND)
        self.assertEqual(self.motion(), [])
        self.assertEqual(self.c.status()["picked_up"], True)

    def test_shake_while_held_startles_without_legs(self):
        self.run_ms(400, **LIFT)
        self.mover.calls.clear()
        for _ in range(3):
            self.run_ms(companion.STEP_MS, ez=1.0, **IN_HAND)
            self.run_ms(300, **IN_HAND)
        self.assertEqual(self.motion(), [])
        self.assertEqual(self.buzzer.tunes.count(companion.SOUNDS["startle"]), 1)
        self.assertEqual(self.c.status()["picked_up"], True)

    def test_touch_while_held_is_cradled(self):
        """Still, soft held lights, and at most one chirp per CRADLE_SOUND_GAP_S."""
        self.run_ms(400, **LIFT)
        self.mover.calls.clear()
        chirp, held = companion.SOUNDS["chirp"], self.led.shown
        for _ in range(4):
            self.run_ms(200, pads=(TOUCHED, None), **IN_HAND)
            self.run_ms(1000, **IN_HAND)
            self.assertNotEqual(self.led.shown, held)
        self.assertEqual(self.motion(), [])
        self.assertEqual(self.buzzer.tunes.count(chirp), 1)
        self.run_ms(companion.CRADLE_SOUND_GAP_S * 1000, **IN_HAND)
        self.run_ms(200, pads=(TOUCHED, None), **IN_HAND)
        self.run_ms(200, **IN_HAND)
        self.assertEqual(self.buzzer.tunes.count(chirp), 2)

    def test_touch_while_flipped_tickles(self):
        self.run_ms(1000, az=-1.0)
        self.mover.calls.clear()
        for _ in range(3):
            self.run_ms(200, pads=(TOUCHED, None), az=-1.0)
            self.run_ms(200, az=-1.0)
        self.assertEqual(self.motion(), [("play", "companion")])
        self.assertEqual(self.buzzer.tunes.count(companion.SOUNDS["giggle"]), 1)
        self.run_ms(companion.TICKLE_GAP_S * 1000, az=-1.0)
        self.run_ms(200, pads=(TOUCHED, None), az=-1.0)
        self.run_ms(200, az=-1.0)
        self.assertEqual(len(self.motion()), 2)

    def test_touch_masks_bump(self):
        self.run_ms(200, pads=(TOUCHED, None))
        self.run_ms(200)
        self.run_ms(companion.STEP_MS, ez=1.0)
        self.run_ms(300)
        self.assertEqual([e for _, e in self.c.status()["events"]], ["bump", "pat"])
        self.assertNotIn(("play", "companion"), self.mover.calls)
        self.run_ms(2000)
        self.run_ms(companion.STEP_MS, ez=1.0)
        self.assertIn(("play", "companion"), self.mover.calls)

    def test_app_in_control_skips_motion_until_quiet(self):
        self.mover.accept, self.mover.idle = False, 1
        self.run_ms(1500, pads=(TOUCHED, TOUCHED))
        self.assertEqual(self.mover.calls, [("action", "dance", "companion")])
        self.assertNotEqual(self.led.shown, [0] * 10)
        self.assertIn(companion.SOUNDS["excited"], self.buzzer.tunes)
        self.run_ms(30000)
        self.assertEqual(len(self.mover.calls), 1)
        self.mover.accept, self.mover.idle = True, self.mover.QUIET_S + 1
        self.run_ms(1500, pads=(TOUCHED, TOUCHED))
        self.assertEqual(self.mover.calls[-1], ("action", "dance", "companion"))

    def test_dark_drains_energy(self):
        e0 = self.c.energy
        self.run_ms(1500, light=200)
        self.run_ms(60000, light=200)
        self.assertTrue(self.c.sensors.dark)
        self.assertLess(self.c.energy, e0 - 0.5)

    def test_touch_toggle_skips_reaction(self):
        settings.set(touch=False)
        self.c.reload_settings()
        self.run_ms(300, pads=(TOUCHED, None))
        self.run_ms(200)
        self.assertEqual(self.c.last_event, "pat")
        self.assertEqual([e for _, e in self.c.status()["events"]], ["pat"])
        self.assertEqual(self.mover.calls, [])
        self.assertEqual(self.buzzer.tunes, [])

    def test_an_empty_battery_dozes_off_quietly_and_stays_still(self):
        n, tunes = len(self.mover.calls), len(self.buzzer.tunes)
        self.power = power.EMPTY
        self.run_ms(100)
        self.assertTrue(self.c.asleep)
        self.assertTrue(self.c.status()["low_battery"])
        self.run_ms(300, pads=(TOUCHED, None))
        self.run_ms(60000)
        self.assertEqual((len(self.mover.calls), len(self.buzzer.tunes)), (n, tunes))

    def test_asleep_and_untouched_for_ten_minutes_it_powers_off(self):
        self.fall_asleep()
        self.run_ms(companion.DOZE_S * 1000 - 5000)
        self.run_ms(300, pads=(TOUCHED, None))  # a touch restarts the count
        self.run_ms(companion.DOZE_S * 1000 - 5000)
        self.assertEqual(self.dozes, 0)
        self.run_ms(10000)
        self.assertEqual(self.dozes, 1)

    def test_on_usb_it_keeps_sleeping_and_asks_again_later(self):
        self.on_usb = True
        self.fall_asleep()
        self.run_ms(companion.DOZE_S * 1000 + 1000)
        self.assertEqual(self.dozes, 1)
        self.assertTrue(self.c.asleep)
        self.run_ms(companion.DOZE_S * 1000)
        self.assertEqual(self.dozes, 2)

    def test_the_doze_toggle_turns_it_off(self):
        settings.set(doze=False)
        self.c.reload_settings()
        self.fall_asleep()
        self.run_ms(companion.DOZE_S * 2000)
        self.assertEqual(self.dozes, 0)

    def test_a_low_battery_only_ends_idle_play(self):
        self.power = power.LOW
        self.run_ms(100)
        self.assertFalse(self.c.asleep)
        self.assertTrue(self.c.status()["low_battery"])
        n = len(self.mover.calls)
        self.run_ms(300, pads=(TOUCHED, None))
        self.run_ms(1000)
        self.assertGreater(len(self.mover.calls), n)  # a pat is still answered
        n = len(self.mover.calls)
        self.run_ms(120000)
        self.assertEqual(len(self.mover.calls), n)  # but it does not wander on its own

    def test_sleep_changes_are_reported_once(self):
        calls = []
        self.c.on_sleep = calls.append
        self.power = power.EMPTY
        self.run_ms(5000)
        self.assertEqual(calls, [True])
        self.power = power.OK
        self.c.energy = 1.0
        self.run_ms(300)
        self.assertEqual(calls, [True, False])
        self.c.stopped()
        self.assertEqual(calls, [True, False])

    def test_stopping_while_asleep_reports_awake(self):
        calls = []
        self.c.on_sleep = calls.append
        self.power = power.EMPTY
        self.run_ms(100)
        self.c.stopped()
        self.assertEqual(calls, [True, False])
        self.assertEqual(self.led.shown, [0] * companion.LED_COUNT)


class SettingsTest(unittest.TestCase):
    def test_round_trip_and_validation(self):
        old, settings.PATH = settings.PATH, os.path.join(tempfile.mkdtemp(), "c.json")
        self.addCleanup(setattr, settings, "PATH", old)
        self.assertEqual(settings.get(), settings.DEFAULTS)
        settings.set(sounds=False)
        self.assertEqual(settings.get(), dict(settings.DEFAULTS, sounds=False))
        for bad in ({"nope": True}, {"touch": 1}):
            with self.assertRaises(ValueError):
                settings.set(**bad)
        with open(settings.PATH, "w") as f:
            f.write('{"walking": false, "touch": "x", "other": 1}')
        self.assertEqual(settings.get(), dict(settings.DEFAULTS, walking=False))


class ReplayTest(unittest.TestCase):
    """scripts/replay.py on a synthetic recording: still, then a lift."""

    def setUp(self):
        import importlib.util

        path = os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts", "replay.py")
        spec = importlib.util.spec_from_file_location("replay", path)
        self.replay = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.replay)
        self.csv = os.path.join(tempfile.mkdtemp(), "lift.csv")
        cols = ["light", "t_ms", "ax", "ay", "az", "gx", "gy", "gz", "roll", "pitch", "touch0",
                "touch1", "ex", "ey", "ez", "dead", "busy", "led"]  # matched by name, not order
        self.busy_csv = os.path.join(os.path.dirname(self.csv), "busy.csv")
        for path, busy in ((self.csv, 0), (self.busy_csv, 1)):
            with open(path, "w") as f:
                f.write(",".join(cols) + "\n")
                for t in range(0, 4000, STEP):
                    s = dict(STILL, **(LIFT if t >= 3000 else {}))
                    s.update(t_ms=t, touch0=1000 + (t // STEP) % 2 * 4, touch1=1000,
                             busy=busy if t >= 2900 else 0)
                    f.write(",".join(str(s[c]) for c in cols) + "\n")

    def run_main(self, *args, path=None):
        import io

        out = io.StringIO()
        return self.replay.main(list(args) + [path or self.csv], out), out.getvalue()

    def test_recordings_stay_quiet(self):
        """Real recordings (fixtures/): lying limp, with the dead X axis flipping and light stuck
        at 0; and standing up while moving (ey, ez there are a - gravity(roll, pitch))."""
        for args in ((), ("--walking",)):
            name = "stand_up.csv" if args else "soak_limp.csv"
            code, text = self.run_main("--set", "imu_warmup_ms=0", "--expect", "", *args,
                                       path=os.path.join(FIXTURES, name))
            self.assertEqual(code, 0, text)

    def test_pressing_shell_is_hold_not_pickup(self):
        """Real recording: hard presses on the shell rock and tilt the robot while standing."""
        code, text = self.run_main("--set", "imu_warmup_ms=0",
                                   path=os.path.join(FIXTURES, "touch_hold.csv"))
        self.assertEqual(code, 0, text)
        events = text.split("summary: ")[1].split()
        self.assertIn("hold@10.8s", events)
        self.assertFalse([e for e in events if e.startswith("pickup")], text)

    def test_shake_then_set_down(self):
        """Real recording: picked up from standing, shaken, set back on its feet."""
        code, text = self.run_main("--set", "imu_warmup_ms=0",
                                   path=os.path.join(FIXTURES, "shake_set_down.csv"))
        self.assertEqual(code, 0, text)
        names = [e.split("@")[0] for e in text.split("summary: ")[1].split()]
        self.assertEqual(names[1], "pickup")
        self.assertIn("shake", names)
        self.assertEqual(names[-1], "putdown")

    def test_summary_and_expect(self):
        code, text = self.run_main("--expect", "pickup")
        self.assertEqual(code, 0, text)
        self.assertIn("summary: pickup@3.", text)

    def test_busy_rows_suppress_pickup(self):
        code, text = self.run_main("--expect", "", path=self.busy_csv)
        self.assertEqual(code, 0, text)

    def test_wrong_expect_fails(self):
        code, text = self.run_main("--expect", "pickup,putdown")
        self.assertEqual(code, 1)
        self.assertIn("FAIL", text)

    def test_set_overrides_threshold(self):
        code, text = self.run_main("--set", "pick_gyro_dps=1000", "--expect", "")
        self.assertEqual(code, 0, text)
        self.assertIn("no events", text)


if __name__ == "__main__":
    unittest.main()
