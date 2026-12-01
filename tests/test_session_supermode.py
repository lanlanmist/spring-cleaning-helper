# -*- coding: utf-8 -*-
"""S7.6：超能模式的编排接进 `Session`。

被测的是**接线**，不是编排本身（那在 `tests/test_flow.py`）：

- `run()` 开头先 `flow.open()`，并把交回来的那一屏当第一轮现场；
- 组结束不再点「再来一组」，改问 `flow.next_quiz()`；
- 这一屏认不出时算一次 `flow.refresh()`（有上限），换不到就停；
- 没挂 flow 时一切照旧（经典流程不受影响）。

用 `FakeFlow` 顶替编排：它按调用顺序吐 `(frame, lines)`，并把调用名记下来。
"""

import unittest

import numpy as np

from core.session import Session
from tests.fakes import FakeAdb, FakeClock, RecordingHooks
from tests.test_session_fsm import run_config

FRAME = np.zeros((1000, 600, 3), dtype=np.uint8)


def line(y, text, x=0):
    return ([[x, y], [x + 200, y], [x + 200, y + 20], [x, y + 20]], text)


QUESTION = [line(500, "A. 选项甲"), line(560, "B. 选项乙")]
GROUP_END = [line(100, "再来一组")]
UNKNOWN = [line(900, "一屏认不出的字")]


class FakeFlow:
    """编排替身：`open / next_quiz / refresh` 依次吐预设的那几屏。"""

    def __init__(self, *pages):
        self.queue = list(pages)
        self.calls = []

    def _take(self, name):
        self.calls.append(name)
        return self.queue.pop(0) if self.queue else (None, [])

    def open(self):
        return self._take("open")

    def next_quiz(self):
        return self._take("next")

    def refresh(self):
        return self._take("refresh")


def make(flow=None, frames=None, answerer=None):
    hooks = RecordingHooks()
    clock = FakeClock()
    adb = FakeAdb(frames if frames is not None else [FRAME])
    session = Session(
        adb, run_config(), hooks,
        ocr=lambda frame: [],
        answerer=answerer,
        clock=clock.now, waiter=clock.advance, flow=flow)
    return session, hooks, adb


class OpenTest(unittest.TestCase):
    def test_run_starts_from_the_flow_page(self):
        """编排交回来的那一屏直接用：不再重复截图，也照样能答题。"""
        flow = FakeFlow((FRAME, QUESTION))
        session, hooks, adb = make(flow=flow,
                                   answerer=lambda q, o, miss=0: "A")
        # 题目解析不是这一拍的被测对象（`tests/test_parse_page.py` 管它），
        # 这里只关心“编排交来的那一屏有没有被当成答题页处理”
        session._parse_page = lambda frame, lines: (
            "题干", {"A": {"text": "选项甲", "pos": (100.0, 510.0)},
                     "B": {"text": "选项乙", "pos": (100.0, 570.0)}})
        session._wait_and_submit = lambda timeout: True
        session.run(max_rounds=1)
        self.assertEqual(["open"], flow.calls)
        self.assertEqual(0, adb.screencaps, "第一轮不该再截一次图")
        self.assertIn("页面状态：question", hooks.texts())
        self.assertEqual([(100, 510)], adb.taps)
        self.assertFalse(session.stop_event.is_set())

    def test_open_failure_ends_the_run_quietly(self):
        flow = FakeFlow()                     # open 交回 (None, [])
        session, hooks, adb = make(flow=flow)
        self.assertEqual(0, session.run())
        self.assertEqual([], adb.taps)
        self.assertIn("超能模式：没能进入答题页", hooks.texts())
        self.assertIn(">>> 自动化已安全停止，本次共完成 0 题。", hooks.texts())
        self.assertFalse(session.is_running)

    def test_classic_run_does_not_call_the_flow(self):
        flow = FakeFlow((FRAME, QUESTION))
        session, _hooks, _adb = make(flow=None)
        session._pending = (FRAME, QUESTION)
        session._wait_and_submit = lambda timeout: True
        session._handle_question = lambda frame, lines: True
        self.assertTrue(session.run_once())
        self.assertEqual([], flow.calls)


class TurnTest(unittest.TestCase):
    def test_group_end_asks_for_the_next_card(self):
        flow = FakeFlow((FRAME, QUESTION))
        session, hooks, adb = make(flow=flow)
        session._pending = (FRAME, GROUP_END)
        self.assertTrue(session.run_once())
        self.assertEqual(["next"], flow.calls)
        # 新卡的这一屏排在下一轮，本轮不点「再来一组」
        self.assertEqual([], adb.taps)
        self.assertEqual(QUESTION, session._pending[1])
        self.assertIn("超能模式：本组已结束", hooks.texts())

    def test_next_turn_clears_the_old_question_context(self):
        """换卡后上一题的作答现场必须清掉，否则会按旧题去点选项。"""
        flow = FakeFlow((FRAME, QUESTION))
        session, _hooks, _adb = make(flow=flow)
        session.answer_ctx = {"key": "old", "answer": "B", "clicked": {"B"},
                              "tapped": {}, "miss": 0}
        session.pending_record = {"question": "旧题"}
        session.state = "question"
        session._pending = (FRAME, GROUP_END)
        self.assertTrue(session.run_once())
        self.assertIsNone(session.answer_ctx)
        self.assertIsNone(session.pending_record)
        self.assertIsNone(session.state)

    def test_no_more_cards_stops_the_run(self):
        flow = FakeFlow()                     # next_quiz 交回 (None, [])
        session, hooks, _adb = make(flow=flow)
        session._pending = (FRAME, GROUP_END)
        self.assertFalse(session.run_once())
        self.assertTrue(session.stop_event.is_set())
        self.assertIn("没有可继续的任务卡", hooks.texts())

    def test_unrecognised_page_counts_as_a_refresh(self):
        flow = FakeFlow((FRAME, QUESTION))
        session, hooks, _adb = make(flow=flow)
        session._pending = (FRAME, UNKNOWN)
        self.assertTrue(session.run_once())
        self.assertEqual(["refresh"], flow.calls)
        self.assertIn("这一屏认不出", hooks.texts())

    def test_refresh_failure_stops_the_run(self):
        flow = FakeFlow()
        session, hooks, _adb = make(flow=flow)
        session._pending = (FRAME, UNKNOWN)
        self.assertFalse(session.run_once())
        self.assertEqual(["refresh"], flow.calls)
        self.assertTrue(session.stop_event.is_set())
        self.assertIn("没有可继续的任务卡", hooks.texts())

    def test_group_end_still_taps_replay_without_flow(self):
        """没挂编排时组结束的老行为不变（点「再来一组」）。"""
        session, hooks, adb = make(flow=None)
        session._pending = (FRAME, GROUP_END)
        self.assertTrue(session.run_once())
        self.assertEqual([(100, 110)], adb.taps)
        self.assertIn("点击“再来一组”", hooks.texts())


class PendingTest(unittest.TestCase):
    def test_pending_is_consumed_once(self):
        session, hooks, adb = make(flow=None)
        session._pending = (FRAME, QUESTION)
        session._handle_question = lambda frame, lines: True
        self.assertTrue(session.run_once())
        self.assertEqual(0, adb.screencaps)
        self.assertFalse(session.run_once())      # ocr 返回空 → 本轮失败
        self.assertEqual(1, adb.screencaps)
        self.assertIn("OCR 识别失败或无内容", hooks.texts())


if __name__ == "__main__":
    unittest.main()
