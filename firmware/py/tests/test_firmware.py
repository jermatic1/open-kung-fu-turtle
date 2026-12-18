import contextlib
import importlib.util
import io
import math
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "stubs"), os.path.dirname(HERE)]

import esp32
import turtle_motor
import machine
import neopixel
import robot
from robot import _music, adc, buzzer, led


def words():
    return [c[1:] for c in turtle_motor.calls if c[0] == "set"]


class Servo(unittest.TestCase):
    def setUp(self):
        turtle_motor.calls.clear()

    def test_servo_packs_word(self):
        robot.servo(40, 1000, 5, 2)
        self.assertEqual(words(), [(9000, 9000, 5 << 24 | 2 << 16 | 1000, 9000)])


class Music(unittest.TestCase):
    def test_notes_octaves_and_ticks(self):
        self.assertEqual(_music.parse("c5:2 e5:2 g5:4"), [(523, 200), (659, 200), (784, 400)])
        self.assertEqual(_music.parse("a c c# db r:1 c6:8"),
                         [(440, 400), (262, 400), (277, 400), (277, 400), (0, 100), (1047, 800)])

    def test_buzzer_plays_queue(self):
        from robot._ticker import ticker

        buzzer.close()
        esp32.RMT.log.clear()
        buzzer.music("c5:2 e5:2")
        self.assertTrue(buzzer.playing())
        timer = machine.Timer.instances[0]  # the shared ticker
        steps = 0
        while buzzer.playing():
            timer.fire()
            steps += 1
        self.assertEqual(steps, 23)  # two 200 ms notes and two 5 ms gaps in 20 ms ticks, then done
        self.assertNotIn(buzzer._player, ticker.jobs)
        # Square waves at 523 Hz and 659 Hz (half periods in 1 us ticks) repeated for 200 ms each,
        # then the channel is freed.
        self.assertEqual(esp32.RMT.log, [("init", 1000000), ("loops", 104), ("pulses", (956, 956)),
                                         ("loops", 131), ("pulses", (758, 758)), ("deinit", None)])


class Peripherals(unittest.TestCase):
    def test_battery_table(self):
        mv = adc.raw_to_mv
        self.assertEqual([mv(0), mv(1483), mv(2387), mv(5000)], [0, 3000, 4400, 4400])
        self.assertEqual(mv(1515), 3000 + int(100 * 32 / 65))
        self.assertEqual(mv(2000), 3700 + int(100 * 83 / 87))
        self.assertEqual(mv(100), int(3000 * 100 / 1483))

    def test_trimmed_mean(self):
        self.assertEqual(adc.trimmed_mean([1, 100, 10, 20, 0]), 10)

    def test_battery_and_light_sampling(self):
        turtle_motor.aux_samples[:] = [(v, 0, 0) for v in (1483, 1483, 1483, 0, 4095)]
        self.assertEqual(robot.adc.battery(), 3000)
        turtle_motor.aux_samples[:] = [(0, 0, v) for v in (5, 6, 7, 8, 9)]
        self.assertEqual(robot.light.val(), 7)

    def test_battery_uses_calibrated_ratio(self):
        from unittest import mock

        from robot import _hw, battery

        turtle_motor.aux_samples[:] = [(600, 0, 0)] * 6
        with mock.patch.object(_hw, "load_motor_cfg", return_value={"battery_ratio": 7.0}):
            self.assertEqual(battery.val(), 4200)

    def test_led(self):
        led.on(0xFF0000)
        strip = led._strip
        self.assertEqual(strip.pixels, [(255, 0, 0)] + [(0, 0, 0)] * 9)
        led.on([0x0000FF] * 20)
        self.assertEqual(strip.pixels, [(0, 0, 255)] * 10)
        led.on([1, 2])
        self.assertEqual(strip.pixels[:3], [(0, 0, 1), (0, 0, 2), (0, 0, 0)])
        led.off()
        self.assertEqual(strip.pixels, [(0, 0, 0)] * 10)

    def test_mic_record_is_wav(self):
        import wave

        import turtle_mic
        from robot import mic

        calls = []
        start = turtle_mic.start
        turtle_mic.start = lambda **opts: calls.append(opts)
        try:
            data = mic.record(0.5, dsr=8, clk_inv=True)
        finally:
            turtle_mic.start = start
        self.assertEqual(calls, [{"rate": 16000, "dsr": 8, "clk_inv": True}])
        self.assertIsNone(turtle_mic.started)
        with wave.open(io.BytesIO(data)) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()),
                             (1, 2, 16000, 8000))
            self.assertEqual(w.readframes(2), bytes(range(4)))

    def test_touch_and_identity(self):
        self.assertEqual(robot.touch.val(), (101, 102))
        self.assertEqual((robot.model(), robot.id()), ("KT2", "010203040506"))
        self.assertEqual(robot.motion.rpy(), (1.0, 2.0, 3.0))


def reconstruct(a1, a2, sign=1.0):
    """Mirror of reconstruct_dead_axis() in turtle_imu.c."""
    return sign * math.sqrt(max(0.0, 1.0 - a1 * a1 - a2 * a2))


class DeadAxis(unittest.TestCase):
    def test_side_tilt(self):
        self.assertAlmostEqual(reconstruct(0.77, -0.59), 0.2429, places=3)
        self.assertAlmostEqual(reconstruct(0.77, -0.59, -1.0), -0.2429, places=3)

    def test_level_and_upright(self):
        self.assertEqual(reconstruct(0.0, 1.0), 0.0)
        self.assertEqual(reconstruct(0.0, 0.0), 1.0)

    def test_acceleration_clamps_to_zero(self):
        self.assertEqual(reconstruct(1.0, 0.5), 0.0)


class ImuCal(unittest.TestCase):
    def setUp(self):
        from robot import _hw, motion

        self.motion, self.hw = motion, _hw
        self.path = os.path.join(tempfile.mkdtemp(), "imu_cal.json")
        self.addCleanup(shutil.rmtree, os.path.dirname(self.path))
        motion.CAL_FILE = self.path
        _hw.imu_cal((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))

    def load(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.motion._load_cal()
        return buf.getvalue()

    def test_save_applies_and_reloads(self):
        self.motion.save_cal((0, -0.0029, 0.005), (1, 0.9994, 0.9752))
        self.hw.imu_cal((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
        self.assertEqual(self.load(), "")
        self.assertEqual(self.hw.imu_cal(), ((0, -0.0029, 0.005), (1, 0.9994, 0.9752)))

    def test_missing_file_is_silent(self):
        self.assertEqual(self.load(), "")
        self.assertEqual(self.hw.imu_cal()[1], (1.0, 1.0, 1.0))

    def test_malformed_files_are_ignored_with_one_line(self):
        for text in ("{not json", '{"offset": [0, 0, 0]}', '{"offset": [1], "scale": [1, 1, 1]}'):
            with open(self.path, "w") as f:
                f.write(text)
            out = self.load()
            self.assertEqual(len(out.splitlines()), 1, text)
            self.assertEqual(self.hw.imu_cal(), ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)))

    def test_calibrate_folds_flat_offset_into_saved_cal(self):
        import turtle_imu
        from unittest import mock

        self.hw.imu_cal((0.0, 0.1, 0.0), (1.0, 2.0, 1.0))
        with mock.patch.object(self.motion, "_running", True), \
                mock.patch.object(self.hw, "sleep_ms", lambda ms: None), \
                mock.patch.object(turtle_imu, "offsets", [(0.0, 0.02, -0.01), (0, 0, 0)]):
            self.assertEqual(self.motion.calibrate(), (1.0, 2.0))
            turtle_imu.offsets[0] = (0.0, 0.0, 0.5)
            with self.assertRaises(ValueError):
                self.motion.calibrate()
        self.hw.imu_cal((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
        self.load()
        offset, scale = self.hw.imu_cal()
        self.assertEqual(scale, (1.0, 2.0, 1.0))
        for got, want in zip(offset, (0.0, 0.14, -0.01)):
            self.assertAlmostEqual(got, want)


def load_installer():
    path = os.path.join(HERE, "..", "..", "scripts", "install_via_micropython.py")
    spec = importlib.util.spec_from_file_location("installer", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakePartition:
    RUNNING = 0
    writes = {}
    boot = None

    def __init__(self, addr, size=0x600000):
        self.addr, self.size = addr, size

    def get_next_update(self):
        return FakePartition(0x630000, self.size)

    def info(self):
        return (0, 0x11, self.addr, self.size, "app2", False)

    def writeblocks(self, blk, buf):
        assert len(buf) == 4096
        FakePartition.writes[blk] = bytes(buf)

    def readblocks(self, blk, buf):
        buf[:] = FakePartition.writes[blk]

    def set_boot(self):
        FakePartition.boot = self.addr


class Installer(unittest.TestCase):
    def setUp(self):
        FakePartition.writes, FakePartition.boot = {}, None
        self.mod = load_installer()
        self.ns = {}
        esp32 = types.ModuleType("esp32")
        esp32.Partition = lambda kind: FakePartition(0x30000)
        esp32.Partition.RUNNING = 0
        sys.modules["esp32"] = esp32
        self.addCleanup(sys.modules.pop, "esp32", None)
        self.codes = []

    def remote(self, code):
        self.codes.append(code)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(code, self.ns)
        return buf.getvalue()

    def image(self, n):
        return b"\xe9" + bytes((i * 7) % 256 for i in range(n - 1))

    def test_stream_pads_verifies_and_sets_boot(self):
        data = self.image(10000)
        msgs = []
        crc = self.mod.install(data, self.remote, 8192, set_boot=True, log=msgs.append)
        self.assertEqual(crc, zlib.crc32(data) & 0xFFFFFFFF)
        flat = b"".join(FakePartition.writes[i] for i in sorted(FakePartition.writes))
        self.assertEqual(sorted(FakePartition.writes), [0, 1, 2])
        self.assertEqual(flat[:10000], data)
        self.assertEqual(flat[10000:], b"\xff" * (len(flat) - 10000))
        self.assertEqual(FakePartition.boot, 0x630000)
        self.assertIn("100%", msgs)
        self.assertEqual(len([c for c in self.codes if c.startswith("_w(")]), 2)

    def test_refusals(self):
        with self.assertRaises(SystemExit):
            self.mod.install(b"\x00" + bytes(100), self.remote, log=lambda m: None)
        with self.assertRaises(SystemExit):
            self.mod.install(self.image(0x600001), self.remote, log=lambda m: None)
        self.assertEqual(FakePartition.writes, {})

    def test_crc_mismatch_blocks_boot(self):
        data = self.image(5000)

        def corrupting(code):
            out = self.remote(code)
            if code.startswith("_crc"):
                return "CRC32 00000000\n"
            return out

        with self.assertRaises(SystemExit):
            self.mod.install(data, corrupting, set_boot=True, log=lambda m: None)
        self.assertIsNone(FakePartition.boot)

    def test_reset_timeout_counts_as_success(self):
        def remote(code):
            if code == self.mod.DEVICE_RESET:
                raise subprocess.TimeoutExpired("mpremote", 15)
            return self.remote(code)

        msgs = []
        self.mod.install(self.image(5000), remote, reset=True, log=msgs.append)
        self.assertEqual(msgs[-1], "reset sent")




class LegsMath(unittest.TestCase):
    CFG = {"forward_sign": [1, -1, 1, -1], "down_guess": [739, 2749, 2719, 998]}

    def test_round_trip_both_sides(self):
        from robot import legs
        for ch in range(4):
            for deg in (-30, 0, 15, 40):
                pv = legs.deg_to_pv(ch, deg, self.CFG)
                self.assertAlmostEqual(legs.pv_to_deg(ch, pv, self.CFG), deg, delta=0.2)

    def test_forward_is_mirrored(self):
        from robot import legs
        self.assertGreater(legs.deg_to_pv(0, 10, self.CFG), 739)
        self.assertLess(legs.deg_to_pv(1, 10, self.CFG), 2749)

    def test_dead_zone_refused(self):
        from robot import legs
        with self.assertRaises(ValueError):
            legs.deg_to_pv(0, -70, self.CFG)



class Gait(unittest.TestCase):
    def test_wave_shape(self):
        from robot import gait

        vals = [gait.wave(i / 16) for i in (0, 1, 3, 4.5, 8, 11, 14, 16)]
        self.assertEqual(vals, [0, 1, 1, 0.5, 0, -1, -1, 0])

    def test_diagonals_oppose_and_sides_scale_independently(self):
        from robot import gait

        fl, fr, rl, rr = gait.pose(3.5 / 16, 20, 20)
        self.assertEqual((fl, fr, rl), (20, -20, -20))
        self.assertGreater(rr, 0)
        fl, fr, rl, _ = gait.pose(3.5 / 16, 30, 10)
        self.assertEqual((fl, fr, rl), (30, -10, -30))
        fl, fr, rl, _ = gait.pose(3.5 / 16, 20, -20)
        self.assertEqual((fl, fr, rl), (20, 20, -20))


class MoverHarness(unittest.TestCase):
    """Drives robot.mover with a fake clock under the LegsMath motor config."""
    CFG = {"forward_sign": [-1, 1, -1, 1], "down_guess": [739, 2749, 2719, 998],  # as on the robot
           "legs": {"front_left": 2, "front_right": 3, "rear_left": 0, "rear_right": 1}}

    def setUp(self):
        import time
        from unittest import mock

        from robot import _hw, mover

        self.mover, self.now = mover, 0
        for target, name, value in ((_hw, "load_motor_cfg", lambda: self.CFG),
                                    (_hw, "sleep_ms", self.sleep_ms),
                                    (mover, "_now_ms", lambda: self.now),
                                    (time, "ticks_diff", lambda a, b: a - b),
                                    (time, "sleep", None)):
            patcher = mock.patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        mover.coast()
        mover._fault = mover._last_app_ms = mover._blocked = None
        turtle_motor.fault_flags[:] = [False] * 4
        turtle_motor.fb[:] = self.CFG["down_guess"]
        turtle_motor.calls.clear()

    def run_ms(self, ms):
        for _ in range(ms // 20):
            self.now += 20
            self.mover.tick()

    def sleep_ms(self, ms):
        self.run_ms(max(ms, 20))

    def angles(self):
        from robot import legs

        last = {}
        for c in turtle_motor.calls:
            if c[0] == "set_target":
                last[c[1]] = legs.pv_to_deg(c[1], c[2], self.CFG)
        return [last[ch] for ch in legs.channels()]

    def assertAngles(self, expected):
        for got, want in zip(self.angles(), expected):
            self.assertAlmostEqual(got, want, delta=0.2)


class Mover(MoverHarness):

    def test_keyframes_hit_each_frame_then_hold(self):
        self.mover.play([(0.2, [10, 10, 10, 10]), (0.4, [-10, 0, 10, 20])])
        self.run_ms(100)
        self.assertAngles([5, 5, 5, 5])
        self.run_ms(100)
        self.assertAngles([10, 10, 10, 10])
        self.run_ms(200)
        self.assertAngles([0, 5, 10, 15])
        self.run_ms(200)
        self.assertAngles([-10, 0, 10, 20])
        self.assertFalse(self.mover.busy())
        turtle_motor.calls.clear()
        self.run_ms(100)
        self.assertAngles([-10, 0, 10, 20])
        self.assertEqual(self.mover.status()["program"], "hold")

    def test_then_coast(self):
        self.mover.play([(0.1, [10, 10, 10, 10])], then="coast")
        self.run_ms(100)
        self.assertEqual(turtle_motor.calls[-4:], [("coast", ch) for ch in range(4)])
        self.assertIsNone(self.mover.status()["program"])
        self.assertFalse(machine.Timer.instances[0].active)

    def test_walk_ramps_up_follows_gait_and_stops_at_stand(self):
        from robot import gait

        self.mover.walk(20, 10, period=1.0)
        self.run_ms(20)
        self.assertAngles(gait.pose(0.02, 1, 0.5))
        self.run_ms(580)
        self.assertAngles(gait.pose(0.6, 20, 10))
        self.mover.stop_walk()
        self.run_ms(400)
        self.assertEqual(self.mover.status()["program"], "hold")
        self.assertAngles([0, 0, 0, 0])

    def test_drive_dead_man(self):
        from robot import gait

        self.mover.drive(20, 20)
        self.run_ms(600)
        self.mover.drive(20, -20)
        self.run_ms(200)
        phase = self.mover._prog.phase
        self.assertAngles(gait.pose(phase, 20, 0))
        self.run_ms(400)
        self.assertEqual(self.mover.status()["program"], "walk")
        self.assertAngles(gait.pose(self.mover._prog.phase, 20, -20))
        self.run_ms(1000)
        self.assertEqual(self.mover.status()["program"], "hold")
        self.assertAngles([0, 0, 0, 0])

    def test_companion_waits_for_app_quiet(self):
        mover = self.mover
        mover.hold([5, 5, 5, 5])
        self.assertFalse(mover.hold([9, 9, 9, 9], source="companion"))
        self.run_ms(400)
        self.assertFalse(mover.busy())
        self.assertFalse(mover.walk(20, 20, source="companion"))
        self.assertEqual(mover.status()["source"], "app")
        self.now += mover.QUIET_S * 1000
        self.assertGreaterEqual(mover.app_idle_s(), mover.QUIET_S)
        self.assertTrue(mover.hold([9, 9, 9, 9], source="companion"))
        self.assertEqual(mover.status()["source"], "companion")

    def test_fault_coasts_and_is_reported_until_next_command(self):
        self.mover.walk(20, 20)
        self.run_ms(100)
        turtle_motor.fault_flags[2] = True
        self.run_ms(20)
        self.assertEqual(turtle_motor.calls[-4:], [("coast", ch) for ch in range(4)])
        status = self.mover.status()
        self.assertEqual((status["program"], status["fault"]), (None, (False, False, True, False)))
        self.mover.hold([0, 0, 0, 0])
        self.assertIsNone(self.mover.status()["fault"])
        self.assertEqual(turtle_motor.fault_flags, [False] * 4)

    def test_blocking_wrappers_return_when_engine_is_done(self):
        from robot import gait, legs

        legs.hold([10, 10, 10, 10], 0.5)
        self.assertEqual(self.now, 800)
        self.assertEqual(self.mover.status()["program"], "hold")
        gait.walk(1.0, 20)
        self.assertEqual(self.now, 800 + 300 + 1400)  # glide to stand, walk, ramp down
        self.assertEqual(self.mover.status()["program"], "hold")
        self.assertAngles([0, 0, 0, 0])


class Actions(MoverHarness):
    def setUp(self):
        super().setUp()
        from robot import actions

        from unittest import mock

        mock.patch.object(actions, "_sound").start()
        self.addCleanup(mock.patch.stopall)

    def test_actions_start_by_leaving_the_last_posture(self):
        from unittest import mock
        from robot import actions

        self.assertEqual(actions.play("sit"), actions.seconds("sit"))
        self.run_ms(int(actions.seconds("sit") * 1000) + 100)
        self.assertEqual(actions.posture(), "sitting")
        self.assertEqual(actions.play("sit"), 0.3)  # already sitting: just settles
        self.run_ms(400)
        unsit = sum(t for t, _ in actions.UNSIT)
        self.assertEqual(actions.play("stand"), unsit + actions.seconds("stand"))
        self.run_ms(240)
        self.assertAngles([a * 0.4 for a in actions.SIT_LOW])  # tipping forward, 240 of 600 ms
        self.run_ms(int((unsit + actions.seconds("stand")) * 1000))
        self.assertAngles(actions.STAND)  # the turn over the top ends at the standing angles
        self.assertEqual(actions.posture(), actions.STANDING)
        self.assertEqual(actions.play("dance"), actions.seconds("dance"))
        self.run_ms(240)
        self.assertAngles([a * 0.8 for a in [20, -20, -20, 20]])  # straight into the dance

    def test_the_imu_says_what_the_robot_rests_on(self):
        from unittest import mock
        from robot import actions

        for tilt, posture, first in (((0, 80), "sitting", actions.SIT_LOW),
                                     ((0, -80), "headstand", actions.NOSE_LOW),
                                     ((150, -80), "headstand", actions.NOSE_LOW),
                                     ((0, -6), actions.STANDING, actions.STAND)):
            self.mover.hold(actions.STAND)
            self.run_ms(2000)
            with mock.patch.object(actions.motion, "tilt", return_value=tilt):
                self.assertEqual(actions.posture(), posture)
                self.assertTrue(actions.play("stand"))
            self.run_ms(240)
            self.assertAngles([a * 0.4 for a in first])  # 240 of the first keyframe's 600 ms
        self.mover.hold(actions.STAND)
        with mock.patch.object(actions.motion, "tilt", return_value=(150, 0)):  # on its back
            self.assertEqual(actions.posture(), "back")
            self.assertTrue(actions.play("stand"))
        self.run_ms(1700)  # 1.5 s squared up, then half-way through the 0.4 s rear kick
        self.assertAngles([0, 0, 90, 90])

    def test_rest_lies_down_only_when_level_and_still(self):
        from unittest import mock
        import turtle_imu
        from robot import actions

        for az in (0.6, -1.0):  # tilted; on its back
            with mock.patch.object(turtle_imu, "status", return_value={"az": az}):
                self.assertFalse(actions.rest())
        with mock.patch.object(turtle_imu, "gyro", return_value=(0, 60, 0)):  # being handled
            self.assertFalse(actions.rest())
        with mock.patch.object(actions._hw, "usb_connected", return_value=True):  # on a desk
            self.assertFalse(actions.rest())
        self.assertTrue(actions.rest())
        self.run_ms(1200)
        self.assertAngles(actions.STAND)  # all legs under the body first
        self.run_ms(2200)
        self.assertAngles(actions.FLAT)
        self.assertIsNone(self.mover.status()["program"])  # coasting

    def test_catalog_lists_every_action_in_order(self):
        from robot import actions

        cat = actions.catalog()
        self.assertEqual([a["name"] for a in cat], [a[0] for a in actions._ACTIONS])
        for a in cat:
            self.assertEqual(sorted(a), ["label", "name", "seconds", "stunt"])
            self.assertTrue(0 < a["seconds"] <= 10, a)
        self.assertEqual([a["name"] for a in cat if a["stunt"]], ["headstand", "flip", "somersault"])

    def test_recovery_swings_feet_that_are_under_the_body_over_the_top(self):
        from unittest import mock
        from robot import actions

        from robot import legs
        import turtle_motor

        saved = list(turtle_motor.fb)
        self.addCleanup(lambda: turtle_motor.fb.__setitem__(slice(None), saved))

        def recovery(pose, tilt=(0, -5)):
            for ch, a in zip(legs.channels(), pose):  # the pots read this pose
                turtle_motor.fb[ch] = legs.deg_to_pv(ch, a, self.CFG)
            with mock.patch.object(actions.motion, "tilt", return_value=tilt):
                frames, level = actions.recovery()
            return [(t, [round(a) for a in p]) for t, p in frames], level

        self.assertEqual(recovery(actions.STAND), ([], None))
        self.assertEqual(recovery(actions.FLAT), ([], None))  # feet splayed outward: a plain lift
        frames, level = recovery(actions.CURL)  # rear feet under the belly: rear legs over the top
        self.assertEqual(level, 90)
        self.assertEqual([p for _, p in frames],
                         [[40, 40, d, d] for d in (120, 180, 270, 360, 360)])
        frames, _ = recovery(actions.NOSE_LOW)  # front feet under the chin: front legs over
        self.assertEqual(frames[0][1], [-120, -120, 0, 0])
        frames, _ = recovery(actions.STAND, tilt=(0, 80))  # upright on the rump: tip, then over
        self.assertEqual([p for _, p in frames][:3], [[0, 0, 55, 55], [0, 0, 55, 55], [0, 0, 120, 120]])
        self.assertEqual(frames[-1][1], [0, 0, 360, 360])
        frames, _ = recovery(actions.STAND, tilt=(0, -80))  # on its head
        self.assertEqual(frames[0][1], [-55, -55, 0, 0])
        self.assertEqual(frames[-1][1], [-360, -360, 0, 0])
        frames, _ = recovery([-60, -60, 0, 0], tilt=(0, -80))  # feet already past the tip: no pull back
        self.assertEqual(frames[0][1], [-60, -60, 0, 0])
        self.assertEqual(recovery(actions.CURL, tilt=(150, 0)), (actions.KICK_UP, actions.FULL))

    def test_a_move_through_the_pot_gap_jumps_to_the_far_keyframe(self):
        self.mover.play([(1.0, [0, 0, 0, 100])])  # rear right crosses its gap (about 65..85)
        self.run_ms(300)
        self.assertAngles([0, 0, 0, 30])
        self.run_ms(400)
        self.assertAngles([0, 0, 0, 100])
        self.run_ms(300)
        self.assertAngles([0, 0, 0, 100])

    def test_keyframe_steps_go_the_short_way_round(self):
        self.mover.play([(0.5, [0, 0, 180, 180]), (0.5, [0, 0, 270, 270]), (0.5, [0, 0, 360, 360]),
                         (0.5, [0, 0, 0, 0]), (0.5, [0, 0, -90, -90])])
        self.run_ms(1240)
        self.assertAngles([0, 0, -46.8, -46.8])  # 270 -> 360 keeps going forward: 313
        self.run_ms(760)
        self.assertAngles([0, 0, 0, 0])  # 360 -> 0 is no move at all
        self.run_ms(240)
        self.assertAngles([0, 0, -43.2, -43.2])  # 0 -> -90 goes backward, 240 of 500 ms

    def test_a_leg_starting_in_its_gap_goes_straight_to_the_keyframe(self):
        from robot import legs
        import turtle_motor
        self.mover.coast()
        turtle_motor.fb[1] = legs.PV_MAX + 40  # rear right pot reads inside its gap
        self.assertEqual(legs.angles()[3], None)
        self.assertTrue(self.mover.play([(0.4, [0, 0, 0, 20])]))
        self.run_ms(20)
        self.assertAngles([0, 0, 0, 20])

    def test_power_level_is_raised_only_while_the_action_plays(self):
        import turtle_motor
        from robot import actions

        base = turtle_motor.tuning["max_level"]
        actions.play("kick")
        self.assertEqual(turtle_motor.tuning["max_level"], 90)
        self.run_ms(int(actions.seconds("kick") * 1000) + 400)
        self.assertEqual(turtle_motor.tuning["max_level"], base)
        actions.play("somersault")
        self.assertEqual(turtle_motor.tuning["max_level"], 100)
        self.mover.coast()
        self.assertEqual(turtle_motor.tuning["max_level"], base)

    def test_every_action_runs_to_its_end_within_leg_limits(self):
        from robot import actions

        for name, _, then, _, _ in actions._ACTIONS:
            self.mover.coast()
            seconds = actions.play(name)
            self.assertTrue(seconds, name)
            self.assertTrue(actions.busy(), name)
            self.run_ms(int(seconds * 1000) + 400)
            status = self.mover.status()
            self.assertIsNone(status["fault"], name)
            self.assertFalse(actions.busy(), name)
            self.assertEqual(status["program"], None if then == "coast" else "hold", name)

    def test_another_app_command_ends_action_busy(self):
        from robot import actions

        actions.play("dance")
        self.mover.drive(10, 10)
        self.assertFalse(actions.busy())


def load_webapp():
    """robot.webapp with its network and server modules faked; handlers are plain functions."""
    from unittest import mock

    class App:
        def __getattr__(self, method):
            return lambda *a: (lambda fn: fn)

    fakes = {"turtle_sys": types.ModuleType("turtle_sys")}
    for name in ("portal", "udp", "web", "wifi"):
        fakes["robot." + name] = types.ModuleType("robot." + name)
    fakes["robot.web"].app = App()
    with mock.patch.dict(sys.modules, fakes):
        sys.modules.pop("robot.webapp", None)
        import robot.webapp as webapp
    return webapp


class Power(MoverHarness):
    def setUp(self):
        super().setUp()
        from robot import power

        self.power = power
        self.mv, self.charging, self.usb = 4000, False, False
        self.parks, self.sounds, self.offs = 0, 0, []
        self.w = self.watch()

    def watch(self, **kw):
        return self.power.Watch(read_mv=lambda: self.mv, charging=lambda: self.charging,
                                usb=lambda: self.usb, park=self.park, sound=self.sound,
                                power_off=self.offs.append, **kw)

    def park(self):  # like actions.park(): a 1 s lie-down as a "power" command
        self.parks += 1
        self.mover.play([(1.0, actions_flat())], "coast", "power")

    def sound(self):
        self.sounds += 1

    def watch_ms(self, ms):
        for _ in range(ms // self.power.STEP_MS):
            self.run_ms(self.power.STEP_MS)
            self.w.step(self.now)

    def readings(self, n):
        self.watch_ms(self.power.EVERY_MS * n)

    def test_low_warns_once_and_empty_parks_blocks_and_powers_off(self):
        p = self.power
        self.w.step(0)
        self.assertEqual((self.w.state, self.w.mv), (p.OK, 4000))
        self.mv = 3550
        self.readings(2)
        self.assertEqual(self.w.state, p.OK)  # not until CONFIRM readings agree
        self.readings(1)
        self.assertEqual((self.w.state, self.sounds), (p.LOW, 1))
        self.assertTrue(self.mover.play([(0.3, [10, 10, 10, 10])]))  # moves are still allowed
        self.usb = True  # on the computer: parked, awake
        self.mv = 3400
        self.readings(3)
        self.assertEqual((self.w.state, self.parks, self.sounds, self.offs), (p.EMPTY, 1, 1, []))
        self.assertFalse(self.mover.play([(0.3, [10, 10, 10, 10])]))
        self.assertFalse(self.mover.walk(20, 20, 1.0, seconds=1, source="companion"))
        self.assertTrue(self.mover.play([(0.3, [0, 0, 0, 0])], "coast", "power"))
        self.readings(3)
        self.assertEqual((self.w.state, self.parks, self.offs), (p.EMPTY, 1, []))  # parked once
        self.charging = True
        self.watch_ms(p.STEP_MS)
        self.assertEqual((self.w.state, self.sounds), (p.LOW, 1))  # the block lifts at once
        self.assertTrue(self.mover.play([(0.3, [10, 10, 10, 10])]))
        self.mv = 3900
        self.readings(3)
        self.assertEqual(self.w.state, p.OK)
        self.assertEqual(self.w.status(), {"state": p.OK, "mv": 3900, "charging": True})

    def test_empty_off_the_computer_powers_off_once_the_park_is_over(self):
        p = self.power
        self.mv = 3300
        self.w.step(0)  # the first reading counts alone
        self.assertEqual((self.w.state, self.parks), (p.EMPTY, 1))
        self.watch_ms(500)
        self.assertEqual(self.offs, [])  # still lying down
        self.watch_ms(1500)
        self.assertEqual(self.offs[:1], [p.WAKE_MS])  # the real one never returns

    def test_waking_from_the_sleep_needs_more_than_a_rested_pack(self):
        p = self.power
        self.w = self.watch(woke=True)
        self.mv = 3500  # above EMPTY_MV: the pack only recovered a little while resting
        self.w.step(0)
        self.watch_ms(1500)
        self.assertEqual((self.w.state, self.offs[:1]), (p.EMPTY, [p.WAKE_MS]))
        self.w, self.offs = self.watch(woke=True), []
        self.mv = 3700
        self.w.step(0)
        self.watch_ms(1500)
        self.assertEqual((self.w.state, self.offs), (p.OK, []))

    def test_readings_wait_for_the_legs_to_settle(self):
        p = self.power
        self.w.step(0)
        self.mv = 3300
        self.assertTrue(self.mover.play([(9.0, [30, 30, 30, 30])]))  # moving until 9.3 s
        self.watch_ms(p.EVERY_MS)  # due at 10 s, but the landing is still settling
        self.assertEqual((self.w.state, self.w.mv), (p.OK, 4000))
        self.watch_ms(2000)
        self.assertEqual((self.w.state, self.w.mv), (p.OK, 3300))  # one reading so far
        self.readings(2)
        self.assertEqual(self.w.state, p.EMPTY)


def actions_flat():
    from robot import actions

    return actions.FLAT


class WebApi(unittest.TestCase):
    def setUp(self):
        from unittest import mock

        self.webapp = load_webapp()
        self.now = 0
        self.drive = mock.patch.object(self.webapp.mover, "drive", return_value=True).start()
        mock.patch.object(self.webapp.mover, "status", return_value={"program": "walk"}).start()
        mock.patch.object(self.webapp.legs, "coast").start()
        mock.patch.object(self.webapp.time, "ticks_ms", lambda: self.now, create=True).start()
        mock.patch.object(self.webapp.time, "ticks_diff", lambda a, b: a - b, create=True).start()
        self.addCleanup(mock.patch.stopall)

    def post(self, handler, body):
        return handler(types.SimpleNamespace(json=body))

    def test_drive_arcade_mapping(self):
        amp = self.webapp.DRIVE_AMP
        for (x, y), want in (((3, -0.5), (amp / 2, -amp)), ((0, 7), (amp, amp)),
                             ((0.5, 0), (amp / 2, -amp / 2)), ((0.04, -0.04), (0, 0))):
            self.assertEqual(self.post(self.webapp.drive, {"x": x, "y": y}), {"program": "walk"})
            self.assertEqual(self.drive.call_args.args, want, (x, y))

    def test_drive_ignored_shortly_after_stop(self):
        self.webapp.stop(None)
        self.now += 900
        self.assertEqual(self.post(self.webapp.drive, {"x": 0, "y": 1}),
                         {"program": "walk", "ignored": True})
        self.drive.assert_not_called()
        self.now += 100
        self.assertEqual(self.post(self.webapp.drive, {"x": 0, "y": 1}), {"program": "walk"})
        self.drive.assert_called_once()

    def test_drive_rejects_bad_input_and_reports_refusal(self):
        self.assertEqual(self.post(self.webapp.drive, {"x": "left", "y": 0})[1], 400)
        self.drive.return_value = False
        self.assertEqual(self.post(self.webapp.drive, {"x": 0, "y": 1})[1], 409)


class Static(unittest.TestCase):
    def test_gzip_only_when_accepted(self):
        import gzip
        from unittest import mock

        deps = os.path.join(HERE, "..", "..", "deps")
        src = [os.path.join(deps, d, "src") for d in os.listdir(deps) if d.startswith("microdot-")]
        with mock.patch.object(sys, "path", src + sys.path), mock.patch.dict(sys.modules):
            sys.modules.pop("robot.web", None)
            from robot import web
            from microdot.microdot import NoCaseDict
        self.addCleanup(delattr, robot, "web")
        page = b"<p>hi</p>"
        web.ASSETS[:] = [{"/index.html.gz": gzip.compress(page)}]
        for accept, encoding in (("gzip, deflate", "gzip"), ("identity", None)):
            req = types.SimpleNamespace(headers=NoCaseDict({"accept-encoding": accept}))
            res = web.static(req, "")
            self.assertEqual(gzip.decompress(res.body) if encoding else res.body, page)
            self.assertEqual(res.headers.get("Content-Encoding"), encoding)
            self.assertEqual(res.headers["Content-Type"], "text/html")


class Record(unittest.TestCase):
    def setUp(self):
        from robot import record

        self.record = record
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.dir, record.DIR = record.DIR, os.path.join(tmp, "rec")
        self.addCleanup(setattr, record, "DIR", self.dir)

    def test_csv_header_and_row(self):
        turtle_motor.aux_samples[:] = [(0, 0, 7)]
        f = self.record._open("pick-up_1")
        f.write(self.record._sample(40))
        f.close()
        with open(self.record.path("pick-up_1")) as f:
            self.assertEqual(f.read().splitlines(), [
                "t_ms,ax,ay,az,gx,gy,gz,roll,pitch,touch0,touch1,light,ex,ey,ez,dead,busy,led",
                "40,0.010,-0.020,1.000,0.5,-0.5,0.0,1.0,2.0,101,102,7,0.003,-0.004,0.005,x,0,0.00"])
        self.assertEqual([r["name"] for r in self.record.files()], ["pick-up_1"])
        self.assertTrue(self.record.delete("pick-up_1"))
        self.assertEqual(self.record.files(), [])

    def run_record(self, fail=False):
        """_run for 1 s on a fake clock; returns the writes made to the file."""
        import time
        from unittest import mock

        from robot import _hw

        now = [0]
        writes = []

        class File:
            closed = False

            def write(self, data):
                if fail:
                    raise OSError(28)
                writes.append(data)

            def close(self):
                self.closed = True

        def sleep_ms(ms):
            self.assertEqual(writes, [])
            now[0] += ms

        for target, name, value in ((time, "ticks_ms", lambda: now[0]),
                                    (time, "ticks_diff", lambda a, b: a - b),
                                    (time, "ticks_add", lambda a, b: a + b),
                                    (_hw, "sleep_ms", sleep_ms)):
            patcher = mock.patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        turtle_motor.aux_samples[:] = [(0, 0, 7)] * 50
        self.record._state.update(running=True, name="r", t0=0)
        f = File()
        with contextlib.redirect_stdout(io.StringIO()):
            self.record._run(f, 1)
        self.assertTrue(f.closed)
        self.assertFalse(self.record.status()["running"])
        return writes

    def test_rows_are_written_once_at_the_end(self):
        writes = self.run_record()
        self.assertEqual(len(writes), 1)
        self.assertEqual(len(writes[0].splitlines()), 1000 // self.record.PERIOD_MS)

    def test_failed_write_still_stops(self):
        self.assertEqual(self.run_record(fail=True), [])

    def test_names_are_restricted(self):
        for bad in ("", "Pickup", "../x", "a" * 33, "a.b"):
            self.assertFalse(self.record.valid_name(bad), bad)
            with self.assertRaises(ValueError):
                self.record.path(bad)


class Dns(unittest.TestCase):
    QUERY = bytes.fromhex("abcd01000001000000000000") + b"\x07example\x03com\x00"

    def test_a_query_resolves_to_portal(self):
        from robot import _dns

        r = _dns.reply(self.QUERY + b"\x00\x01\x00\x01", "192.168.4.1")
        self.assertEqual(r[:2], b"\xab\xcd")
        self.assertEqual(r[6:8], b"\x00\x01")
        self.assertEqual(r[-4:], bytes([192, 168, 4, 1]))

    def test_other_types_get_no_answer_and_junk_is_ignored(self):
        from robot import _dns

        r = _dns.reply(self.QUERY + b"\x00\x1c\x00\x01", "192.168.4.1")
        self.assertEqual(r[6:8], b"\x00\x00")
        self.assertIsNone(_dns.reply(b"\x00" * 8, "192.168.4.1"))


class FakeBuzzer:
    def __init__(self):
        self.tunes, self.busy = [], False

    def music(self, text):
        self.tunes.append(text)
        self.busy = True

    def playing(self):
        return self.busy


class FakeLed:
    def __init__(self):
        self.calls = []

    def on(self, color):
        self.calls.append(("on", color))

    def off(self):
        self.calls.append(("off",))


class Voice(unittest.TestCase):
    def setUp(self):
        import turtle_voice
        from unittest import mock
        from robot import _hw, voice

        self.voice, self.sr = voice, turtle_voice
        turtle_voice.events.clear()
        turtle_voice.muted = False
        self.buzzer, self.led = FakeBuzzer(), FakeLed()
        self.job = voice.Voice(_hw, self.buzzer, self.led)
        self.play = mock.patch.object(voice.actions, "play", return_value=True).start()
        self.walk = mock.patch.object(voice.mover, "walk", return_value=True).start()
        self.stop = mock.patch.object(voice.mover, "stop", return_value=True).start()
        self.sounds = {"sounds": True, "voice": True}
        mock.patch.object(voice.settings, "get", lambda: self.sounds).start()
        self.addCleanup(mock.patch.stopall)

    def say(self, command_id):
        self.sr.events.append(command_id)
        self.job.tick()

    def test_phrase_table(self):
        phrases = dict(self.voice.phrases())
        self.assertEqual(len(phrases), len(set(phrases.values())))
        self.assertNotIn(self.voice.WAKE, phrases)
        names = [arg for _, kind, arg in self.voice.COMMANDS.values() if kind == "action"]
        self.assertEqual(len(names), 14)
        self.assertTrue(all(n in self.voice.actions.ACTIONS for n in names))

    def test_commands_dispatch_as_app(self):
        ids = {text: i for i, text in self.voice.phrases()}
        self.say(ids["lie down"])
        self.play.assert_called_once_with("lie_down", "app")
        self.say(ids["turn right"])
        self.walk.assert_called_once_with(20, -20, 1.0, seconds=3, source="app")
        self.say(ids["walk backward"])
        self.assertEqual(self.walk.call_args.args[:2], (-20, -20))
        self.say(ids["stop"])
        self.stop.assert_called_once_with("app")
        self.assertEqual(self.job.last, "stop")

    def test_unknown_id_and_empty_queue_do_nothing(self):
        self.job.tick()
        self.say(999)
        self.assertEqual((self.play.called, self.walk.called, self.stop.called), (False, False, False))

    def test_wake_chirps_flashes_and_mutes(self):
        self.say(self.voice.WAKE)
        self.assertEqual(self.buzzer.tunes, [self.voice.CHIRP])
        self.assertEqual(self.led.calls, [("on", self.voice.FLASH_COLOR)])
        self.assertTrue(self.sr.muted)
        self.buzzer.busy = False
        self.job.tick()
        self.assertFalse(self.sr.muted)

    def test_wake_is_silent_with_sounds_off(self):
        self.sounds["sounds"] = False
        self.say(self.voice.WAKE)
        self.assertEqual(self.buzzer.tunes, [])
        self.assertEqual(self.led.calls, [("on", self.voice.FLASH_COLOR)])
        self.assertFalse(self.sr.muted)

    def test_pause_keeps_the_models_loaded_but_stops_listening(self):
        self.sr.init(self.voice.phrases())
        self.addCleanup(self.sr.deinit)
        self.voice._job = self.job
        self.addCleanup(setattr, self.voice, "_job", None)
        self.addCleanup(self.voice.pause, False)
        self.voice.pause(True)
        self.assertEqual((self.sr.state, self.voice.status()["listening"]), ("paused", False))
        self.voice.pause(False)
        self.assertEqual((self.sr.state, self.voice.status()["listening"]), ("running", True))

    def test_muted_whenever_the_buzzer_plays(self):
        seen = []
        for busy in (False, True, True, False):
            self.buzzer.busy = busy
            self.job.tick()
            seen.append(self.sr.muted)
        self.assertEqual(seen, [False, True, True, False])

    def test_start_reports_why_voice_is_off(self):
        voice = self.voice
        self.addCleanup(voice.stop)
        original = self.sr.init

        def no_model(commands):
            raise OSError("no model installed")

        self.sr.init = no_model
        self.addCleanup(setattr, self.sr, "init", original)
        self.assertFalse(voice.start())
        st = voice.status()
        self.assertEqual((st["listening"], st["error"]), (False, "no model installed"))
        self.sr.init = original
        self.assertTrue(voice.start())
        self.assertEqual((voice.status()["listening"], voice.status()["error"]), (True, None))
        self.assertEqual(self.sr.commands, voice.phrases())
        voice.stop()
        self.assertIsNone(self.sr.commands)

    def test_start_does_nothing_when_the_setting_is_off(self):
        self.sounds["voice"] = False
        self.assertFalse(self.voice.start())
        self.assertIsNone(self.sr.commands)
        self.assertFalse(self.voice.status()["enabled"])


def load_script(name):
    path = os.path.join(HERE, "..", "..", "scripts", name + ".py")
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.pop(0)
    return mod


class ModelRecord(unittest.TestCase):
    def setUp(self):
        self.mod = load_script("model_record")
        self.model = bytes((i * 31) % 251 for i in range(10000))

    def verify(self, sector, data):
        return self.mod.verify(sector, lambda off, n: data[off:off + n])

    def test_record_commits_the_model(self):
        rec = self.mod.build(self.model)
        self.assertEqual(len(rec), 4096)
        self.assertIsNone(self.verify(rec, self.model))

    def test_torn_or_partial_installs_are_rejected(self):
        rec = self.mod.build(self.model)
        self.assertEqual(self.verify(b"\xff" * 4096, self.model), "no model installed")
        self.assertEqual(self.verify(rec[:2] + b"\xff" * 4094, self.model), "no model installed")
        self.assertEqual(self.verify(rec[:4] + b"\xff" * 4092, self.model), "model record invalid")
        self.assertEqual(self.verify(rec[:8] + b"\xff" * 4088, self.model), "model CRC mismatch")
        self.assertEqual(self.verify(rec, self.model[:5000] + b"\xff" * 5000), "model CRC mismatch")
        self.assertEqual(self.verify(rec, self.model[:-1] + b"\x00"), "model CRC mismatch")

    def test_model_must_leave_room_for_the_record(self):
        self.mod.build(bytes(self.mod.max_model_size()))
        with self.assertRaises(ValueError):
            self.mod.build(bytes(self.mod.max_model_size() + 1))
        with self.assertRaises(ValueError):
            self.mod.build(b"")


class FakeModelPartition:
    SIZE = 0x4000
    TYPE_DATA = 1
    blocks = {}
    log = []

    @classmethod
    def find(cls, kind, label=None):
        assert (kind, label) == (cls.TYPE_DATA, "model")
        return [cls()]

    def info(self):
        return (1, 0x82, 0x830000, self.SIZE, "model", False)

    def writeblocks(self, blk, buf):
        assert len(buf) == 4096
        FakeModelPartition.blocks[blk] = bytes(buf)
        FakeModelPartition.log.append(("write", blk))

    def readblocks(self, blk, buf):
        buf[:] = FakeModelPartition.blocks[blk]


class ModelInstaller(unittest.TestCase):
    def setUp(self):
        import turtle_voice

        FakeModelPartition.blocks, FakeModelPartition.log = {}, []
        self.mod = load_script("install_model")
        self.record = load_script("model_record")
        self.ns = {}
        esp32 = types.ModuleType("esp32")
        esp32.Partition = FakeModelPartition
        sys.modules["esp32"] = esp32
        self.addCleanup(sys.modules.pop, "esp32", None)
        turtle_voice.state = "running"
        self.addCleanup(setattr, turtle_voice, "state", "off")

    def remote(self, code):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(code, self.ns)
        return buf.getvalue()

    def test_stops_voice_erases_record_then_commits_last(self):
        import turtle_voice

        model = bytes((i * 7) % 256 for i in range(9000))
        msgs = []
        crc = self.mod.install(model, self.remote, 8192, log=msgs.append)
        self.assertEqual(crc, zlib.crc32(model) & 0xFFFFFFFF)
        self.assertEqual(turtle_voice.state, "off")
        last = FakeModelPartition.SIZE // 4096 - 1
        self.assertEqual(FakeModelPartition.log[0], ("write", last))
        self.assertEqual(FakeModelPartition.log[-1], ("write", last))
        self.assertEqual([b for _, b in FakeModelPartition.log[1:-1]], [0, 1, 2])
        blocks = FakeModelPartition.blocks
        flat = b"".join(blocks[i] for i in range(3))
        self.assertEqual(flat[:9000], model)
        self.assertIsNone(self.record.verify(blocks[last], lambda off, n: flat[off:off + n]))

    def test_oversize_model_is_refused_before_any_write_beyond_the_erase(self):
        with self.assertRaises(SystemExit):
            self.mod.install(bytes(FakeModelPartition.SIZE), self.remote, log=lambda m: None)
        self.assertEqual(sorted(FakeModelPartition.blocks), [FakeModelPartition.SIZE // 4096 - 1])
        self.assertEqual(FakeModelPartition.blocks[FakeModelPartition.SIZE // 4096 - 1], b"\xff" * 4096)

    def test_crc_mismatch_leaves_no_record(self):
        def corrupting(code):
            out = self.remote(code)
            return "CRC32 00000000\n" if code.startswith("_crc") else out

        with self.assertRaises(SystemExit):
            self.mod.install(bytes(5000), corrupting, log=lambda m: None)
        last = FakeModelPartition.SIZE // 4096 - 1
        self.assertEqual(FakeModelPartition.blocks[last], b"\xff" * 4096)

class Doze(MoverHarness):
    """power.doze() and the wake-up sorting in power._resume(), with the hardware layer faked."""

    def setUp(self):
        super().setUp()
        import machine

        from robot import _hw, battery, power

        self.power, self.machine = power, machine
        self.charger, self.host, self.reason = False, False, None
        self.offs, self.parks = [], 0
        for mod, name, fake in [(battery, "usb", lambda: self.charger),
                                (_hw, "usb_connected", lambda: self.host),
                                (_hw, "wake_reason", lambda: self.reason),
                                (_hw, "power_off", lambda ms, touch=False: self.offs.append((ms, touch))),
                                (power, "_park", self.park),
                                (power, "_ticks", lambda: self.now)]:
            self.addCleanup(setattr, mod, name, getattr(mod, name))
            setattr(mod, name, fake)
        machine.RTC._memory = b""

    def park(self):
        self.parks += 1

    def test_doze_parks_and_sleeps_with_touch_wake_but_not_on_usb(self):
        self.charger = True
        self.assertFalse(self.power.doze())
        self.charger, self.host = False, True
        self.assertFalse(self.power.doze())
        self.host = False
        self.assertTrue(self.power.doze())
        self.assertEqual((self.parks, self.offs), (1, [(self.power.DOZE_WAKE_MS, True)]))
        self.assertEqual(self.machine.RTC().memory(), self.power.NOTE_DOZE)

    def test_timer_wake_from_a_doze_sleeps_again_unless_on_usb(self):
        self.machine.RTC._memory = self.power.NOTE_DOZE
        self.reason = "timer"
        self.assertEqual(self.power._resume(), (True, False))
        self.assertEqual(self.offs, [(self.power.DOZE_WAKE_MS, True)])
        self.machine.RTC._memory = self.power.NOTE_DOZE
        self.charger = True
        self.assertEqual(self.power._resume(), (True, False))
        self.assertEqual(len(self.offs), 1)
        self.assertEqual(self.machine.RTC().memory(), b"")

    def test_touch_wake_from_a_doze_stays_up(self):
        self.machine.RTC._memory = self.power.NOTE_DOZE
        self.reason = "touch"
        self.assertEqual(self.power._resume(), (True, True))
        self.assertEqual(self.offs, [])
        self.assertEqual(self.power._resume(), (False, False))  # an ordinary boot


if __name__ == "__main__":
    unittest.main()
