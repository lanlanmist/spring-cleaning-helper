# -*- coding: utf-8 -*-
"""FakeAdb 与 RecordingHooks 的语义。

替身最怕“比真货宽松”：测试里能过、真机上过不去。所以这里逐个钉住
AdbService 的三个行为——帧前进、坐标系与取整、异常类型——以及“帧用尽”
这种只在替身里存在的边界。
"""

import glob
import os
import unittest

import numpy as np
from PIL import Image

from adb_service import AdbError
from core.hooks import FRAME_QUESTION
from tests import REPLAY_DIR
from tests.fakes import FakeAdb, RecordingHooks


def frame(value=0, shape=(2310, 1080, 3)):
    return np.full(shape, value, dtype=np.uint8)


class FakeAdbFramesTest(unittest.TestCase):

    def test_frames_advance_per_screencap(self):
        adb = FakeAdb([frame(0), frame(1)])
        self.assertEqual(0, int(adb.screencap()[0, 0, 0]))
        self.assertEqual(1, int(adb.screencap()[0, 0, 0]))
        self.assertEqual(2, adb.screencaps)

    def test_last_frame_repeats_by_default(self):
        adb = FakeAdb([frame(0), frame(1)])
        for _ in range(5):
            last = adb.screencap()
        self.assertEqual(1, int(last[0, 0, 0]))
        self.assertEqual(5, adb.screencaps)

    def test_exhausted_frames_raise_when_told_to(self):
        adb = FakeAdb([frame(0)], repeat_last=False)
        adb.screencap()
        with self.assertRaises(AdbError):
            adb.screencap()

    def test_no_frames_raises(self):
        with self.assertRaises(AdbError):
            FakeAdb().screencap()

    def test_injected_screencap_failure(self):
        adb = FakeAdb([frame(7), frame(8)])
        adb.fail_screencaps = 1
        with self.assertRaises(AdbError):
            adb.screencap()
        # 失败的那一次不消耗帧号：恢复后仍是第一帧
        self.assertEqual(7, int(adb.screencap()[0, 0, 0]))
        self.assertEqual(8, int(adb.screencap()[0, 0, 0]))

    def test_push_and_reset(self):
        adb = FakeAdb([frame(0)])
        adb.push(frame(9))
        adb.screencap()
        self.assertEqual(9, int(adb.screencap()[0, 0, 0]))
        adb.tap(10, 20)
        adb.reset_taps()
        self.assertEqual([], adb.taps)


class FakeAdbInputTest(unittest.TestCase):

    def test_tap_records_integers(self):
        adb = FakeAdb([frame()])
        adb.tap(539.8, 1201.2)
        self.assertEqual([(539, 1201)], adb.taps)

    def test_swipe_records_duration(self):
        adb = FakeAdb([frame()])
        adb.swipe(540, 1848, 540, 462)
        self.assertEqual([(540, 1848, 540, 462, 400)], adb.swipes)
        adb.swipe(540, 462, 540, 1848, 300)
        self.assertEqual(300, adb.swipes[-1][-1])

    def test_device_info(self):
        adb = FakeAdb([frame()], resolution=(1440, 3200), density=560)
        self.assertEqual((1440, 3200), adb.get_resolution())
        self.assertEqual(560, adb.get_density())
        self.assertEqual([("fake-serial", "FakePhone")], adb.list_devices())

    def test_apply_shell_steps(self):
        adb = FakeAdb([frame()])
        results = adb.apply_shell_steps([("保持常亮", ["shell", "svc"]),
                                         ("禁止锁屏", ["shell", "locksettings"])])
        self.assertEqual([("保持常亮", None), ("禁止锁屏", None)], results)
        self.assertEqual(2, len(adb.shell_steps))


class FakeAdbFromDirTest(unittest.TestCase):

    def test_loads_replay_frames_in_name_order(self):
        folder = os.path.join(REPLAY_DIR, "frames")
        adb = FakeAdb.from_dir(folder)
        self.assertEqual(10, len(adb.frames))
        self.assertEqual((2310, 1080, 3), adb.frames[0].shape)
        # 首帧就是排序后的第一张 png（001_*.png，判分页），名字顺序即可靠
        first = sorted(glob.glob(os.path.join(folder, "*.png")))[0]
        with Image.open(first) as img:
            self.assertTrue(np.array_equal(adb.frames[0],
                                           np.array(img.convert("RGB"))))
        self.assertTrue(os.path.basename(first).startswith("001_"))


class RecordingHooksTest(unittest.TestCase):

    def test_records_every_callback(self):
        hooks = RecordingHooks()
        hooks.on_log("题面已识别")
        hooks.on_stats({"answered": 2})
        hooks.on_frame(frame(shape=(4, 4, 3)), FRAME_QUESTION)
        hooks.on_state("question", None)
        self.assertEqual(["题面已识别"], hooks.logs)
        self.assertEqual([{"answered": 2}], hooks.stats)
        self.assertEqual([(FRAME_QUESTION, (4, 4, 3))], hooks.frames)
        self.assertEqual([("question", None)], hooks.states)
        self.assertIn("题面已识别", hooks.texts())

    def test_stats_snapshot_is_a_copy(self):
        hooks = RecordingHooks()
        stats = {"answered": 1}
        hooks.on_stats(stats)
        stats["answered"] = 99
        self.assertEqual([{"answered": 1}], hooks.stats)


if __name__ == "__main__":
    unittest.main()
