# -*- coding: utf-8 -*-
"""S4.1：Device 把 adb 的异常与锁收成“返回值 + 一条日志”。

这里不测 adb 本身（那是 adb_service 的活儿），只测三件事：
拿到/拿不到锁、异常变成日志而不是往上传、滑动的起止点算得对。
"""

import threading
import unittest

import numpy as np

from adb_service import AdbError
from core.device import Device
from layout_profile import DEFAULT_LAYOUT
from tests.fakes import FakeAdb, RecordingHooks


class BrokenAdb:
    """每个动作都抛 AdbError，用来验证 Device 的兜底。"""

    def __init__(self):
        self.serial = None

    def screencap(self):
        raise AdbError("设备已断开")

    def tap(self, x, y):
        raise AdbError("输入设备不可用")

    def swipe(self, x1, y1, x2, y2, duration_ms=400):
        raise AdbError("滑动被拒绝")

    def get_resolution(self):
        raise AdbError("无法读取分辨率")


class BusyLock:
    """永远抢不到的锁：模拟预览线程正占着 adb。"""

    def __init__(self):
        self.released = 0

    def acquire(self, timeout=None):
        return False

    def release(self):
        self.released += 1


class DeviceTest(unittest.TestCase):

    def setUp(self):
        self.frames = [np.zeros((8, 4, 3), dtype=np.uint8) for _ in range(2)]
        self.adb = FakeAdb(self.frames)
        self.hooks = RecordingHooks()
        self.device = Device(self.adb, self.hooks, timeout=0.01)

    # ------------------------------------------------------------------
    def test_screencap_returns_frame(self):
        frame = self.device.screencap()
        self.assertEqual((8, 4, 3), frame.shape)
        self.assertEqual(1, self.adb.screencaps)

    def test_screencap_returns_none_when_lock_busy(self):
        lock = BusyLock()
        device = Device(self.adb, self.hooks, lock=lock)
        self.assertIsNone(device.screencap())
        self.assertIn("等待 adb 锁超时", self.hooks.texts())
        self.assertEqual(0, self.adb.screencaps)   # 没抢到锁就不该碰 adb
        self.assertEqual(0, lock.released)         # 也没释放别人的锁

    def test_screencap_swallows_adb_error(self):
        device = Device(BrokenAdb(), self.hooks)
        self.assertIsNone(device.screencap())
        self.assertIn("截图失败：设备已断开", self.hooks.texts())

    def test_lock_is_released_after_failure(self):
        lock = threading.Lock()
        device = Device(BrokenAdb(), self.hooks, lock=lock)
        self.assertIsNone(device.screencap())
        self.assertTrue(lock.acquire(timeout=0.01))   # 异常路径也要放锁
        lock.release()

    # ------------------------------------------------------------------
    def test_tap_logs_name_and_position(self):
        self.assertTrue(self.device.tap((10.6, 20.2), "确定"))
        self.assertEqual([(10, 20)], self.adb.taps)
        self.assertIn("已点击“确定” (10, 20)", self.hooks.texts())

    def test_tap_without_name(self):
        self.assertTrue(self.device.tap((1, 2)))
        self.assertIn("已点击 (1, 2)", self.hooks.texts())

    def test_tap_without_position(self):
        self.assertFalse(self.device.tap(None, "选项 C"))
        self.assertIn("未能定位“选项 C”", self.hooks.texts())
        self.assertEqual([], self.adb.taps)

    def test_tap_swallows_adb_error(self):
        device = Device(BrokenAdb(), self.hooks)
        self.assertFalse(device.tap((1, 2), "选项 A"))
        self.assertIn("点击“选项 A”失败：输入设备不可用", self.hooks.texts())

    # ------------------------------------------------------------------
    def test_swipe_records_duration(self):
        self.assertTrue(self.device.swipe(1, 2, 3, 4, 250))
        self.assertEqual([(1, 2, 3, 4, 250)], self.adb.swipes)

    def test_swipe_swallows_adb_error(self):
        device = Device(BrokenAdb(), self.hooks)
        self.assertFalse(device.swipe(1, 2, 3, 4))
        self.assertIn("滑动失败：滑动被拒绝", self.hooks.texts())

    def test_scroll_uses_layout_ratios(self):
        self.assertTrue(self.device.scroll(1000, 2000))
        x, y1, _, y2, _ = self.adb.swipes[0]
        self.assertEqual(500, x)
        self.assertEqual(int(2000 * DEFAULT_LAYOUT.scroll_from_ratio), y1)
        self.assertEqual(int(2000 * DEFAULT_LAYOUT.scroll_to_ratio), y2)

    def test_scroll_reverse_swaps_direction(self):
        self.assertTrue(self.device.scroll(1000, 2000, reverse=True))
        _, y1, _, y2, _ = self.adb.swipes[0]
        self.assertEqual(int(2000 * DEFAULT_LAYOUT.scroll_to_ratio), y1)
        self.assertEqual(int(2000 * DEFAULT_LAYOUT.scroll_from_ratio), y2)

    # ------------------------------------------------------------------
    def test_screen_size(self):
        self.assertEqual((1080, 2310), self.device.screen_size())

    def test_screen_size_failure_returns_none(self):
        device = Device(BrokenAdb(), self.hooks)
        self.assertIsNone(device.screen_size())
        self.assertIn("读取分辨率失败", self.hooks.texts())


class OfflineFlagTest(unittest.TestCase):
    """S8：只有 adb 明说“设备不在了”，`Device.offline` 才置位。

    这个标志是“暂停等重连”的唯一入口——判宽了会把一次解码失败当成掉线
    （空等十分钟），判窄了则真掉线也只是连失败五次后停下。
    """

    def setUp(self):
        self.hooks = RecordingHooks()
        self.adb = FakeAdb([np.zeros((4, 2, 3), dtype=np.uint8)])

    def test_offline_error_sets_the_flag(self):
        self.adb.offline = True
        device = Device(self.adb, self.hooks)
        self.assertIsNone(device.screencap())
        self.assertTrue(device.offline)
        self.assertIn("no devices/emulators found", self.hooks.texts())

    def test_a_successful_frame_clears_the_flag(self):
        self.adb.offline = True
        device = Device(self.adb, self.hooks)
        device.screencap()
        self.assertTrue(device.offline)
        self.adb.offline = False
        self.assertIsNotNone(device.screencap())
        self.assertFalse(device.offline)

    def test_other_errors_leave_the_flag_alone(self):
        self.adb.fail_screencaps = 1
        device = Device(self.adb, self.hooks)
        self.assertIsNone(device.screencap())
        self.assertFalse(device.offline)

    def test_lock_timeout_is_not_offline(self):
        device = Device(self.adb, self.hooks, lock=BusyLock())
        self.assertIsNone(device.screencap())
        self.assertFalse(device.offline)


if __name__ == "__main__":
    unittest.main()
