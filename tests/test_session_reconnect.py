# -*- coding: utf-8 -*-
"""S8：断线自愈接进 `Session`（设备掉线就挂起，回来从当前题接着答）。

这里验的是**接线**，重连节奏本身在 `tests/test_reconnect.py`：

- 截图拿不到且 `Device.offline` 为真：这一轮不算失败，`Reconnector` 说
  回来了就重建 CDP，下一轮重新截一屏、从当前题继续（`answer_ctx` 不动）；
- 普通失败（锁超时、解码失败）绝不进重连：不该因为一次抖动就卡住；
- 等到超时：置停止位，`run()` 的 finally 照常收尾，已导出的记录不丢；
- 用户自己按的停止：不冒充“设备没回来”；
- 回来后走 CDP 的：先关旧连接再 `open()`，重开失败只记一行日志。

替身：`StubReconnector` 说“回没回来”，`FakeAdb` 的 `offline` 造 adb 原文，
`StubCdp` 记 `open/close` 次数——全程不真睡、不碰手机。
"""

import unittest

import numpy as np

from app_state import STATE_PAUSED_OFFLINE, STATE_QUESTION, STATE_RECONNECTING
from core.session import Session
from tests.fakes import FakeAdb, FakeClock, RecordingHooks
from tests.test_session_fsm import run_config

FRAME = np.zeros((1000, 600, 3), dtype=np.uint8)
OFFLINE_TEXT = "adb 返回错误：error: device offline"


def line(y, text, x=0):
    return ([[x, y], [x + 200, y], [x + 200, y + 20], [x, y + 20]], text)


# 一屏答题页：两行选项前缀就够 `detect_state` 判成 STATE_QUESTION
QUESTION_LINES = [line(500, "A. 选项甲"), line(560, "B. 选项乙")]


class StubReconnector:
    """重连器替身：`ok` 说回没回来，`attempts` 模拟中间试了几次。"""

    def __init__(self, ok=True, attempts=(), timeout_s=600.0):
        self.ok = ok
        self.timeout_s = timeout_s
        self.attempts = list(attempts)
        self.calls = 0
        self.on_attempt = None       # 由 Session 在真掉线时接上

    def wait_online(self):
        self.calls += 1
        for count in self.attempts:
            if self.on_attempt is not None:
                self.on_attempt(count)
        return self.ok


class StubCdp:
    """CDP 替身：只关心设备回来后有没有重建通道。"""

    def __init__(self, open_error=None):
        self.open_error = open_error
        self.opens = 0
        self.closes = 0

    def open(self):
        self.opens += 1
        if self.open_error is not None:
            raise self.open_error
        return True

    def close(self):
        self.closes += 1

    def quiz(self):
        return {"ok": False}         # 取不到题就回退 OCR，本文件不关心 CDP 取题


class FakeExporter:
    """导出器替身：只数 `finalize()` 有没有被调用。"""

    def __init__(self):
        self.records = []
        self.finalized = 0

    def add(self, record):
        self.records.append(record)

    def finalize(self):
        self.finalized += 1
        return len(self.records)


def parse_page(frame, lines):
    """答题页解析替身（与 S7.8 的 OCR 用例同口径）：A/B 两行选项。"""
    return ("题干", {"A": {"text": "选项甲", "pos": (100.0, 510.0)},
                     "B": {"text": "选项乙", "pos": (100.0, 570.0)}})


def make(reconnector=None, adb=None, answerer=None, cdp=None, cfg=None,
         exporter=None, submit_ok=True):
    """装一个 Session：OCR 恒返回同一屏答题页，剪贴板为空。"""
    hooks = RecordingHooks()
    clock = FakeClock()
    adb = adb if adb is not None else FakeAdb([FRAME])
    session = Session(
        adb, cfg if cfg is not None else run_config(), hooks,
        ocr=lambda frame: QUESTION_LINES,
        answerer=answerer,
        clock=clock.now, waiter=clock.advance,
        exporter=exporter, clipboard=lambda: "",
        cdp=cdp, reconnector=reconnector)
    session._parse_page = parse_page
    session._wait_and_submit = lambda timeout: submit_ok
    return session, hooks, adb


def offline_adb():
    """第一次截图就报“设备不在了”的假手机（这一帧不消耗）。"""
    adb = FakeAdb([FRAME])
    adb.fail_screencaps = 1
    adb.screencap_error = OFFLINE_TEXT
    return adb


def answer_b(text, options, miss=0):
    return "B"


class DeviceLostTest(unittest.TestCase):
    """掉线这一轮：不算失败，挂起等，回来继续。"""

    def test_offline_round_is_not_a_failure(self):
        stub = StubReconnector(ok=True, attempts=(1,))
        session, hooks, _adb = make(reconnector=stub, adb=offline_adb(),
                                    answerer=answer_b)
        self.assertTrue(session.run_once())
        self.assertEqual(1, stub.calls)
        states = [state for state, _prev in hooks.states]
        self.assertIn(STATE_PAUSED_OFFLINE, states)
        self.assertIn(STATE_RECONNECTING, states)
        self.assertEqual(1, session.stats["reconnect"])
        self.assertIn("设备已回来", hooks.texts())
        self.assertFalse(session.stop_event.is_set())

    def test_run_answers_after_the_device_comes_back(self):
        """重连之后照常截图答题：日志时间线是“离线 → 重连 → 继续”。"""
        session, hooks, adb = make(reconnector=StubReconnector(ok=True),
                                   adb=offline_adb(), answerer=answer_b)
        session.run(max_rounds=2)
        self.assertEqual([(100, 570)], adb.taps)               # 点的是 B
        self.assertIn("截图拿不到：设备离线", hooks.texts())
        self.assertIn("设备已回来，重新截一屏继续当前题", hooks.texts())

    def test_plain_failure_never_waits(self):
        """没有“设备不在了”的原文：普通失败，不进重连。"""
        adb = FakeAdb([FRAME])
        adb.fail_screencaps = 1       # 默认那句“截图失败（FakeAdb 注入）”
        stub = StubReconnector(ok=True)
        session, hooks, _adb = make(reconnector=stub, adb=adb)
        self.assertFalse(session.run_once())
        self.assertEqual(0, stub.calls)
        self.assertNotIn("设备离线", hooks.texts())

    def test_without_adb_it_falls_back_to_a_plain_failure(self):
        """没注入 adb、又没注入重连器：退化成“这一轮失败”，不许抛。"""
        class OfflineDevice:
            offline = True

            def screencap(self):
                return None

        session = Session(None, run_config(), RecordingHooks(),
                          device=OfflineDevice())
        self.assertFalse(session.run_once())
        self.assertFalse(session.stop_event.is_set())


class TimeoutTest(unittest.TestCase):
    """等超了：真停，但现场（导出记录、截图）都留着。"""

    def test_timeout_sets_stop_and_keeps_records(self):
        exporter = FakeExporter()
        stub = StubReconnector(ok=False, attempts=(1, 2, 3))
        session, hooks, _adb = make(reconnector=stub, adb=offline_adb(),
                                    answerer=answer_b, exporter=exporter)
        session.run(max_rounds=1)
        self.assertTrue(session.stop_event.is_set())
        self.assertEqual(1, exporter.finalized)      # run() 的 finally 照常收尾
        self.assertIn("设备没能回来", hooks.texts())
        self.assertIn(">>> 自动化已安全停止", hooks.texts())
        self.assertNotIn("已收到停止请求", hooks.texts())

    def test_user_stop_does_not_blame_the_device(self):
        """等待中用户按停止：Reconnector 说没回来，但不是超时。"""
        stub = StubReconnector(ok=False)
        session, hooks, _adb = make(reconnector=stub, adb=offline_adb())

        def stop_instead_of_waiting():
            session.stop_event.set()
            return False

        stub.wait_online = stop_instead_of_waiting
        self.assertFalse(session.run_once())
        self.assertNotIn("设备没能回来", hooks.texts())


class ChannelTest(unittest.TestCase):
    """设备回来后：走 CDP 的要重建通道，失败只记日志。"""

    def test_recovery_reopens_the_cdp_channel(self):
        cdp = StubCdp()
        session, hooks, _adb = make(reconnector=StubReconnector(ok=True),
                                    adb=offline_adb(), cdp=cdp)
        self.assertTrue(session.run_once())
        self.assertEqual((1, 1), (cdp.opens, cdp.closes))
        self.assertIn("设备已回来", hooks.texts())

    def test_reopen_failure_is_only_logged(self):
        cdp = StubCdp(open_error=RuntimeError("forward 打不通"))
        session, hooks, _adb = make(reconnector=StubReconnector(ok=True),
                                    adb=offline_adb(), cdp=cdp)
        self.assertTrue(session.run_once())
        self.assertFalse(session.stop_event.is_set())
        self.assertIn("设备回来后 CDP 重连失败（forward 打不通）", hooks.texts())


class ResumeTest(unittest.TestCase):
    """恢复后从当前题继续：答案不重发、已点的字母不重点。"""

    def test_same_question_is_not_answered_twice(self):
        calls = []

        def answerer(text, options, miss=0):
            calls.append(text)
            return "A"

        adb = FakeAdb([FRAME])
        session, hooks, _adb = make(reconnector=StubReconnector(ok=True),
                                    adb=adb, answerer=answerer,
                                    submit_ok=False)   # 还没提交：现场必须保留
        self.assertFalse(session.run_once())   # 提交没完成，这一轮算失败
        self.assertEqual(1, len(calls))
        self.assertEqual(1, len(adb.taps))

        adb.fail_screencaps = 1          # 中途掉线一次
        adb.screencap_error = OFFLINE_TEXT
        self.assertTrue(session.run_once())   # 掉线轮：等回来，不算失败
        self.assertEqual(1, len(calls))   # 掉线期间没有重发答案

        self.assertFalse(session.run_once())  # 同一屏再进来：只补点，不重发
        self.assertEqual(1, len(calls))
        self.assertIn("同一题再次进入，复用上次答案：A", hooks.texts())
        self.assertIn("选项 A 已点击过，跳过重复点击", hooks.texts())
        self.assertEqual(1, len(adb.taps))    # 没有重复点同一个选项


class LegacyConfig:
    """没有 `reconnect_timeout_min` 的老配置：等于“这个参数没设”，走默认。"""

    question_limit = 0
    click_response_ms = 0
    step_ms = 0
    scroll_settle_ms = 0
    ai_wait_ms = 0
    save_questions = False
    save_shots = False
    save_records = False
    auto_scroll = False


class FlowTest(unittest.TestCase):
    """超能模式的两处空屏（进答题页 / 换卡）也不能因掉线当场收场。"""

    def offline_session(self):
        session, hooks, _adb = make(reconnector=StubReconnector(ok=True),
                                    adb=offline_adb())
        self.assertIsNone(session.device.screencap())   # 掉一次，置上离线标志
        self.assertTrue(session.device.offline)
        return session, hooks

    def test_open_while_offline_retries_after_recovery(self):
        class StubFlow:
            def __init__(self):
                self.opens = 0

            def open(self):
                self.opens += 1
                return (None, None) if self.opens == 1 else (FRAME,
                                                             QUESTION_LINES)

        session, hooks = self.offline_session()
        session.flow = StubFlow()
        self.assertTrue(session._enter_supermode())
        self.assertEqual(2, session.flow.opens)
        self.assertIn("设备已回来", hooks.texts())

    def test_group_end_while_offline_waits_instead_of_stopping(self):
        class StubFlow:
            def next_quiz(self):
                return None, None

        session, hooks = self.offline_session()
        session.flow = StubFlow()
        self.assertTrue(session._supermode_turn("本组已结束"))
        self.assertFalse(session.stop_event.is_set())
        self.assertNotIn("没有可继续的任务卡", hooks.texts())
        self.assertIn("设备已回来", hooks.texts())


class TimeoutConfigTest(unittest.TestCase):
    """`reconnect_timeout_min`：从 run_config 进来，日志与重连器同一个数。"""

    def test_configured_minutes_reach_both_log_and_reconnector(self):
        cases = [(3, 3.0), (0, 10.0), (None, 10.0)]
        for minutes, expected in cases:
            with self.subTest(minutes=minutes):
                cfg = (LegacyConfig() if minutes is None
                       else run_config(reconnect_timeout_min=minutes))
                session, hooks, _adb = make(adb=offline_adb(), cfg=cfg)
                self.assertTrue(session.run_once())
                self.assertIn("最多 %.0f 分钟" % expected, hooks.texts())
                self.assertEqual(expected * 60.0,
                                 session._built_reconnector.timeout_s)

    def test_state_returns_to_question_after_recovery(self):
        """恢复后下一轮判态把状态带回答题页，界面不再显示“重连中”。"""
        session, _hooks, _adb = make(reconnector=StubReconnector(ok=True),
                                     adb=offline_adb(), answerer=answer_b)
        session.run(max_rounds=2)
        self.assertEqual(STATE_QUESTION, session.state)


if __name__ == "__main__":
    unittest.main()
