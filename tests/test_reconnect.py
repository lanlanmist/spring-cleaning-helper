# -*- coding: utf-8 -*-
"""S8：断线自愈的两半——“这算掉线吗”与“掉线了怎么等”。

真实报文取自 adb 1.0.41（Windows）：拔线、服务被杀、设备被另一台顶掉时，
`screencap()` 抛的 `AdbError` 文本各不相同，所以判定只能靠关键词，不能靠
上游给的类型。等待那一半把时钟与 sleep 全部注入，测试里一秒都不真睡。

为什么不把这件事塞进 `Device`：`Device` 只会说“这一帧没拿到”，它不该知道
“要不要等、等多久、谁来叫醒”。重连是个有节奏的循环，单独一层才好测。
"""

import threading
import unittest

from adb_service import AdbError
from config import RECONNECT_POLL_S
from core.reconnect import Reconnector, looks_offline
from tests.fakes import FakeClock, RecordingHooks


class LooksOfflineTest(unittest.TestCase):
    """只有“设备不在了”才算掉线；其余报错仍走原来的失败计数。"""

    def test_recognizes_real_adb_messages(self):
        for text in (
                "截图失败：adb 返回错误：error: device offline",
                "adb 返回错误：error: no devices/emulators found",
                "adb 返回错误：error: device '46HUDLK7EM' not found",
                "adb 返回错误：error: device unauthorized.",
                "adb 返回错误：error: closed",
                "adb 返回错误：device not found"):
            self.assertTrue(looks_offline(text), text)

    def test_keeps_other_errors_alone(self):
        for text in (
                "截图数据解码失败。",
                "adb 命令超时(20s)：exec-out screencap -p...",
                "尚未选择设备，请先刷新并连接设备。",
                "adb 无法执行：[WinError 2] 系统找不到指定的文件。",
                "未找到 adb：请把 scrcpy 目录中的 adb.exe 复制到项目 adb/ 目录"):
            self.assertFalse(looks_offline(text), text)


class ScriptedAdb:
    """按脚本回答“设备在不在”，并记录 `reconnect()` 被叫了几次。

    脚本项：`True` 在自己、`False` 一台都没有、`"error"` 查列表就抛、
    `"other"` 只有别的设备。用尽后重复最后一项——与“设备再没回来”同义。
    """

    def __init__(self, plan=(), serial="fake-serial"):
        self.plan = list(plan) or [False]
        self.serial = serial
        self.reconnects = 0
        self.reconnect_error = None

    def list_devices(self):
        step = self.plan.pop(0) if len(self.plan) > 1 else self.plan[0]
        if step == "error":
            raise AdbError("adb 返回错误：error: no devices/emulators found")
        if step == "other":
            return [("another-serial", "OtherPhone")]
        return [(self.serial, "FakePhone")] if step else []

    def reconnect(self):
        self.reconnects += 1
        if self.reconnect_error is not None:
            raise AdbError(self.reconnect_error)


def make(plan, timeout_s=600.0, **kwargs):
    """装一套：假手机 + 假时钟 + 记录钩子。`sleep` 直接推进假时钟。"""
    adb = ScriptedAdb(plan)
    clock = FakeClock()
    hooks = RecordingHooks()
    rec = Reconnector(adb, hooks=hooks, clock=clock.now, sleep=clock.advance,
                      timeout_s=timeout_s, **kwargs)
    return rec, adb, clock, hooks


class ReconnectorTest(unittest.TestCase):

    def test_online_at_once_needs_no_reconnect(self):
        rec, adb, clock, hooks = make([True])
        self.assertTrue(rec.wait_online())
        self.assertEqual(0, adb.reconnects)
        self.assertEqual(0.0, clock.slept)      # 一帧都没白等
        self.assertNotIn("正在重连", hooks.texts())

    def test_waits_in_two_second_polls_until_the_device_is_back(self):
        rec, adb, clock, hooks = make([False, False, False, True])
        self.assertTrue(rec.wait_online())
        self.assertEqual(RECONNECT_POLL_S * 3, clock.slept)
        self.assertIn("设备已恢复", hooks.texts())

    def test_reconnect_is_tried_every_fifteen_seconds(self):
        # 21 次查询 = 40s：0s / 16s / 32s 各试一次（15s 的节流按“上次尝试”算）
        rec, adb, clock, hooks = make([False] * 20 + [True])
        self.assertTrue(rec.wait_online())
        self.assertEqual(3, adb.reconnects)
        self.assertIn("第 3 次", hooks.texts())
        self.assertEqual(40.0, clock.slept)     # 20 次离线查询各等 2s

    def test_gives_up_after_the_timeout(self):
        rec, adb, clock, hooks = make([False], timeout_s=60.0)
        self.assertFalse(rec.wait_online())
        self.assertTrue(any("超过" in line and "分钟" in line
                            for line in hooks.logs), hooks.logs)
        self.assertLessEqual(clock.slept, 62.0)     # 到点就走，不多睡

    def test_stop_request_ends_the_wait_at_once(self):
        stop = threading.Event()
        stop.set()
        rec, adb, clock, hooks = make([False], stop_event=stop)
        self.assertFalse(rec.wait_online())
        self.assertEqual(0, adb.reconnects)
        self.assertEqual(0.0, clock.slept)

    def test_query_error_counts_as_offline(self):
        rec, adb, clock, hooks = make(["error", True])
        self.assertTrue(rec.wait_online())
        self.assertEqual(1, adb.reconnects)

    def test_another_device_does_not_count_as_mine(self):
        rec, adb, clock, hooks = make(["other", "other", True])
        self.assertTrue(rec.wait_online())
        self.assertEqual(RECONNECT_POLL_S * 2, clock.slept)

    def test_reconnect_error_is_reported_and_keeps_trying(self):
        rec, adb, clock, hooks = make([False, False, True])
        adb.reconnect_error = "adb 返回错误：error: no offline devices"
        self.assertTrue(rec.wait_online())
        self.assertIn("no offline devices", hooks.texts())

    def test_attempt_counter_reaches_the_callback(self):
        seen = []
        rec, adb, clock, hooks = make([False] * 20 + [True],
                                      on_attempt=seen.append)
        rec.wait_online()
        self.assertEqual([1, 2, 3], seen)

    def test_recovery_line_says_how_long_it_waited(self):
        rec, adb, clock, hooks = make([False, False, True])
        rec.wait_online()
        self.assertIn("等了 4s", hooks.texts())


if __name__ == "__main__":
    unittest.main()
