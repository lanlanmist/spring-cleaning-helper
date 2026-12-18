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

from config import AI_ANSWER_MAX_MISS
from core.session import Session
from tests.fakes import FakeAdb, FakeClock, RecordingHooks
from tests.test_essay import FakeCdp, FakePage
from tests.test_session_fsm import run_config

FRAME = np.zeros((1000, 600, 3), dtype=np.uint8)


def line(y, text, x=0):
    return ([[x, y], [x + 200, y], [x + 200, y + 20], [x, y + 20]], text)


QUESTION = [line(500, "A. 选项甲"), line(560, "B. 选项乙")]
GROUP_END = [line(100, "再来一组")]
UNKNOWN = [line(900, "一屏认不出的字")]


class FakeFlow:
    """编排替身：`open / next_quiz / next_subject / skip_subject / refresh` 依次吐预设的几屏。

    `auto_limit / token / subject` 是 S11 的三样：Session 的预算基线跟着
    `token` 走（换科目才 +1），够数时改问 `next_subject()`，题答不上来时
    改问 `skip_subject()`（S12）。
    """

    def __init__(self, *pages, limit=0, token=1, subject="科技法规"):
        self.queue = list(pages)
        self.calls = []
        self.limit = limit
        self.token = token
        self.subject = subject
        # S22：简答题开关。默认关着，简答用例自己打开——其余用例仍走 OCR 状态机
        self.essay_ready = False
        self.essay_active = False
        self.essay_rules = []

    def auto_limit(self):
        return self.limit

    def _take(self, name):
        self.calls.append(name)
        return self.queue.pop(0) if self.queue else (None, [])

    def open(self):
        return self._take("open")

    def next_quiz(self):
        return self._take("next")

    def next_subject(self):
        return self._take("next_subject")

    def skip_subject(self):
        return self._take("skip_subject")

    def refresh(self):
        return self._take("refresh")


def make(flow=None, frames=None, answerer=None, **overrides):
    hooks = RecordingHooks()
    clock = FakeClock()
    adb = FakeAdb(frames if frames is not None else [FRAME])
    session = Session(
        adb, run_config(**overrides), hooks,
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


class SubjectSwitchTest(unittest.TestCase):
    """S11：本科目够数只换科目，不结束整轮（真机 2026-12-02 的第二个问题）。"""

    def test_reaching_the_budget_switches_to_the_next_subject(self):
        flow = FakeFlow((FRAME, QUESTION), limit=1, token=1)
        session, hooks, _adb = make(flow=flow, question_limit_enabled=False)
        self.assertFalse(session._limit_reached())     # 建立基线（第 1 题起算）
        session.stats["answered"] = 1
        self.assertTrue(session._limit_reached())
        self.assertIn("达到「科技法规」本次上限 1 题", hooks.texts())
        self.assertTrue(session._supermode_next_subject())
        self.assertEqual(["next_subject"], flow.calls)
        self.assertEqual(QUESTION, session._pending[1])
        self.assertFalse(session.stop_event.is_set())

    def test_group_end_on_the_budget_takes_the_next_subject(self):
        """组结束正好卡在上限：不再问 next_quiz，直接换科目。"""
        flow = FakeFlow((FRAME, QUESTION), limit=1, token=1)
        session, _hooks, _adb = make(flow=flow, question_limit_enabled=False)
        self.assertFalse(session._limit_reached())
        session.stats["answered"] = 1
        session._pending = (FRAME, GROUP_END)
        self.assertTrue(session.run_once())
        self.assertEqual(["next_subject"], flow.calls)
        self.assertEqual(QUESTION, session._pending[1])

    def test_no_subject_left_ends_the_run(self):
        flow = FakeFlow(limit=1, token=1)        # next_subject 交回 (None, [])
        session, hooks, _adb = make(flow=flow, question_limit_enabled=False)
        self.assertFalse(session._limit_reached())
        session.stats["answered"] = 1
        self.assertFalse(session._supermode_next_subject())
        self.assertTrue(session.stop_event.is_set())
        self.assertIn("没有可继续的任务卡", hooks.texts())

    def test_without_a_flow_the_limit_still_stops(self):
        """手动上限/经典流程没有“换科目”这回事，照老样子停。"""
        session, _hooks, _adb = make(flow=None, question_limit=2)
        session.stats["answered"] = 2
        self.assertTrue(session._limit_reached())
        self.assertFalse(session._supermode_next_subject())

    def test_manual_limit_on_top_of_supermode_ends_the_run(self):
        """超能模式里又打开了手动上限：那是用户定的总量，到点收工不换科目。"""
        flow = FakeFlow((FRAME, QUESTION), limit=9, token=1)
        session, hooks, _adb = make(flow=flow, question_limit=2,
                                    question_limit_enabled=True)
        session.stats["answered"] = 2
        self.assertTrue(session._limit_reached())
        self.assertFalse(session._supermode_next_subject())
        self.assertEqual([], flow.calls, "不该去换科目")
        self.assertTrue(session.stop_event.is_set())
        self.assertIn("已到手动上限", hooks.texts())


class AnswerMissSkipTest(unittest.TestCase):
    """S12：一道题试够次数仍取不到答案，退出重进换题，而不是整轮停。

    退出再进来 App 会重新随机出题（真机取证 `_build/s12_live/_verify_reroll.py`：
    连进 4 次 `研发陪练/LINUX` 拿到 4 道不同的题），所以这里只要确认“交回了一屏
    新答题页、没停机”即可，具体重进哪个科目由 `tests/test_flow.SkipSubjectTest`
    测。
    """

    def build(self, pages=(), **overrides):
        flow = FakeFlow(*pages, limit=9, token=1)
        overrides.setdefault("question_limit_enabled", False)
        overrides.setdefault("answerer", lambda q, o, miss=0: "")
        session, hooks, _adb = make(flow=flow, **overrides)
        # 题目解析不是这里的被测对象（`tests/test_parse_page.py` 管它）
        session._parse_page = lambda frame, lines: (
            "题干", {"A": {"text": "选项甲", "pos": (100.0, 510.0)},
                     "B": {"text": "选项乙", "pos": (100.0, 570.0)}})
        return session, hooks, flow

    @staticmethod
    def miss(session, times=AI_ANSWER_MAX_MISS):
        """连着答不出答案 `times` 次（同一题共用 ctx，miss 自己累加）。"""
        return [session._handle_question(FRAME, QUESTION) for _ in range(times)]

    def test_misses_trigger_a_reentry_instead_of_stopping(self):
        session, hooks, flow = self.build([(FRAME, QUESTION)])
        results = self.miss(session)
        self.assertEqual([False] * (AI_ANSWER_MAX_MISS - 1) + [True], results)
        self.assertEqual(["skip_subject"], flow.calls)
        self.assertFalse(session.stop_event.is_set())
        self.assertEqual(QUESTION, session._pending[1], "换到的那一屏排给下一轮")
        self.assertIn("本题取不到答案，退出去重进一次换题", hooks.texts())

    def test_manual_limit_still_stops_on_a_miss(self):
        """手动上限是用户定的总量（S10“手动值优先”）：没有换科目这回事。"""
        session, hooks, flow = self.build([(FRAME, QUESTION)],
                                          question_limit_enabled=True)
        self.miss(session)
        self.assertEqual([], flow.calls)
        self.assertTrue(session.stop_event.is_set())
        self.assertIn("已自动停止", hooks.texts())

    def test_no_subject_left_ends_the_run(self):
        """skip_subject 交回空屏（清单里没有别的科目没刷够）：照常收工。"""
        session, hooks, flow = self.build()
        self.miss(session)
        self.assertEqual(["skip_subject"], flow.calls)
        self.assertTrue(session.stop_event.is_set())
        self.assertIn("没有可继续的任务卡", hooks.texts())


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


class FakeExporter(object):
    """只收记录，不落盘。"""

    def __init__(self):
        self.records = []

    def add(self, record):
        self.records.append(record)

    def finalize(self):
        pass


class EssayRoundTest(unittest.TestCase):
    """S22：简答科目不走 OCR 状态机，交给 CDP 一问一答。

    聊天页上的事全在 `tests/test_essay.py`；这里测接线：哪一轮该分流、答完怎么
    记账、答不上来几次会换科目。
    """

    def make_essay(self, page, flow=None, cfg=None, cdp=None,
                   answerer=None):
        flow = flow if flow is not None else FakeFlow((None, []))
        flow.essay_active = True
        flow.essay_ready = True
        hooks = RecordingHooks()
        clock = FakeClock()
        session = Session(
            FakeAdb([FRAME]), cfg or run_config(), hooks,
            ocr=lambda frame: [],
            clock=clock.now, waiter=clock.advance, flow=flow,
            cdp=cdp if cdp is not None else FakeCdp(page),
            essay_answerer=answerer or (lambda question: "风险逐级传导。"))
        return session, hooks, flow

    def test_round_answers_one_question_through_cdp(self):
        page = FakePage(["请说明风险传导的路径", "第二题"])
        session, hooks, _flow = self.make_essay(page)
        self.assertTrue(session.run_once())
        self.assertEqual(1, session.stats["answered"])
        self.assertEqual(["风险逐级传导。"], page.sent)
        self.assertIn("简答题已作答（本次共 1 题）：风险逐级传导。", hooks.texts())

    def test_record_is_marked_as_an_essay_question(self):
        page = FakePage(["请说明风险传导的路径", "第二题"])
        session, _hooks, _flow = self.make_essay(page)
        exporter = FakeExporter()
        session.exporter = exporter
        session.run_once()
        record = exporter.records[0]
        self.assertEqual("简答题", record["qtype"])
        self.assertEqual("请说明风险传导的路径", record["question"])
        self.assertEqual("风险逐级传导。", record["answer"])
        self.assertEqual({}, record["options"])
        self.assertEqual("", record["correct"])

    def test_unreadable_rounds_skip_the_subject(self):
        """题干一直加载不出来：试满次数就按老规矩退出重进，而不是整轮停死。"""
        page = FakePage(["一题"], load_polls=10 ** 6)
        session, hooks, flow = self.make_essay(
            page, cfg=run_config(question_limit_enabled=False))
        for _ in range(AI_ANSWER_MAX_MISS - 1):
            self.assertFalse(session.run_once())
        self.assertFalse(session.run_once())
        self.assertEqual(["skip_subject"], flow.calls)
        self.assertIn("简答题：等「题干加载完成」超时", hooks.texts())

    def test_prepare_essay_needs_cdp_and_a_text_answer_source(self):
        flow = FakeFlow((None, []))
        flow.essay_rules = ["[风险传导]"]
        session, hooks, _adb = make(flow=flow)
        session._prepare_essay()
        self.assertFalse(flow.essay_ready)
        self.assertIn("简答题需要「CDP 取题通道」", hooks.texts())

    def test_prepare_essay_marks_the_flow_ready(self):
        flow = FakeFlow((None, []))
        flow.essay_rules = ["[风险传导]"]
        session, hooks, _flow = self.make_essay(FakePage(["一题"]), flow=flow)
        session._prepare_essay()
        self.assertTrue(flow.essay_ready)
        self.assertNotIn("简答题需要", hooks.texts())


if __name__ == "__main__":
    unittest.main()
