# -*- coding: utf-8 -*-
"""S4.4：从 `AutomationMixin` 搬进 `Session` 的四块流程。

回放镜头（`tests/test_session_fsm.py`）只覆盖“题面/判分页各一帧”的主干；
这里补主干之外的四段，都是 V3.4 在真机上踩出来的：

- 提交轮询：答完题要等“确定”出现，超时或已进判分页各有出路；
- 长题滚动采集：选项被挤出屏幕时逐屏补采，并记下每个字母在第几屏；
- 长题点击：按屏号滚到目标位置再点，找不到字母则弃题点 A；
- 判分页答案被切在屏幕下沿外时补读，以及三类取证截图的序号口径。

全部用 `FakeAdb` + 打桩的 `_snapshot`：既不发 adb 命令，也不跑 OCR。
"""

import threading
import unittest

import numpy as np

from app_state import RunConfig
from config import AI_ANSWER_MAX_MISS
from core.session import Session
from core.vision import Vision
from tests.fakes import FakeAdb, FakeClock, RecordingHooks

FRAME = np.zeros((1000, 600, 3), dtype=np.uint8)


def line(y, text, x=0):
    return ([[x, y], [x + 200, y], [x + 200, y + 20], [x, y + 20]], text)


def run_config(**overrides):
    base = dict(prompt="请只回答案字母", ai_wait_ms=0, click_response_ms=0,
                step_ms=0, scroll_settle_ms=0, question_limit=0,
                save_records=False, save_shots=False, save_questions=False,
                auto_scroll=False)
    base.update(overrides)
    return RunConfig(**base)


def make_session(config=None, adb=None, **kwargs):
    hooks = RecordingHooks()
    clock = FakeClock()
    adb = adb if adb is not None else FakeAdb([FRAME])
    session = Session(
        adb, config or run_config(), hooks,
        ocr=kwargs.pop("ocr", lambda frame: []),
        answerer=kwargs.pop("answerer", None),
        clock=clock.now, waiter=clock.advance, **kwargs)
    return session, hooks, adb, clock


class SubmitTest(unittest.TestCase):
    """`_wait_and_submit`：等“确定”、直接进判分页、超时、停止。"""

    def make(self, lines):
        session, hooks, adb, _clock = make_session()
        session._snapshot = lambda: (FRAME, lines)
        return session, hooks, adb

    def test_submitted_page_is_tapped(self):
        session, _hooks, adb = self.make([line(100, "确定")])
        self.assertTrue(session._wait_and_submit(0.0))
        # box_center(((0,100),(200,100),(200,120),(0,120))) == (100, 110)
        self.assertEqual([(100, 110)], adb.taps)

    def test_direct_result_page_skips_submit(self):
        session, hooks, adb = self.make([line(100, "下一题")])
        self.assertTrue(session._wait_and_submit(0.0))
        self.assertEqual([], adb.taps)
        self.assertIn("页面已直接进入判分页，跳过提交", hooks.texts())

    def test_timeout_is_logged(self):
        session, hooks, _adb = self.make([line(900, "无法识别的文字")])
        shots = []
        session._snapshot = lambda: (shots.append(1),
                                     (FRAME, [line(900, "无法识别的文字")]))[1]
        self.assertFalse(session._wait_and_submit(0.0))
        self.assertIn("等待“确定”按钮超时", hooks.texts())
        # 最少 2 秒 / 0.5 秒一轮 = 4 次；每次都要重新截一帧
        self.assertGreaterEqual(len(shots), 4)

    def test_stop_before_poll_returns_false(self):
        session, _hooks, adb = self.make([line(100, "确定")])
        session.stop_event.set()
        self.assertFalse(session._wait_and_submit(0.0))
        self.assertEqual([], adb.taps)


class LongQuestionCollectTest(unittest.TestCase):
    """`_collect_scrolled`：合并后续屏幕的选项、题干尾部与屏号。"""

    def make(self):
        session, hooks, _adb, _clock = make_session()
        session.scrolls = []
        session._scroll_page = lambda w, h, reverse=False: session.scrolls.append(
            reverse)
        return session, hooks

    def test_merges_options_and_tracks_screen(self):
        session, hooks = self.make()
        screens = iter([(FRAME, [line(10, "第二屏")]), (FRAME, [line(10, "第二屏")])])
        session._snapshot = lambda: next(screens)
        session._parse_page = lambda frame, lines: ("", {
            "C": {"text": "丙", "pos": (10.0, 300.0)},
            "D": {"text": "丁", "pos": (10.0, 400.0)}})
        options = {"A": {"text": "甲", "pos": (10.0, 100.0)},
                   "B": {"text": "乙", "pos": (10.0, 200.0)}}
        question, merged = session._collect_scrolled(
            "题干", options, 600, 1000, [line(10, "第一屏")])
        self.assertEqual("题干", question)
        self.assertEqual(["A", "B", "C", "D"], sorted(merged))
        self.assertEqual(1, session.scroll_index["C"])   # 第 1 屏补到
        self.assertEqual(1, session.scroll_index["D"])
        # 第 2 屏没有新内容：判定到页末，不再往下滚
        self.assertEqual(2, session.scrolled_down)
        self.assertEqual(2, len(session.scrolls))
        self.assertIn("判定已到页末", hooks.texts())

    def test_stops_on_first_screen_without_new_content(self):
        session, hooks = self.make()
        session._snapshot = lambda: (FRAME, [line(10, "第一屏")])
        session._parse_page = lambda frame, lines: ("", {})
        question, merged = session._collect_scrolled(
            "题干", {"A": {"text": "甲", "pos": (10.0, 100.0)}}, 600, 1000,
            [line(10, "第一屏")])
        self.assertEqual(1, session.scrolled_down)
        self.assertEqual(1, len(session.scrolls))
        self.assertIn("判定已到页末", hooks.texts())
        self.assertEqual("题干", question)
        self.assertEqual(["A"], sorted(merged))

    def test_stop_interrupts_scrolling(self):
        session, _hooks = self.make()
        session.stop_event.set()
        session._snapshot = lambda: (FRAME, [])
        question, merged = session._collect_scrolled(
            "题干", {"A": {"text": "甲", "pos": (10.0, 100.0)}}, 600, 1000,
            [line(10, "第一屏")])
        self.assertEqual(0, session.scrolled_down)
        self.assertEqual([], session.scrolls)
        self.assertEqual("题干", question)
        self.assertEqual(["A"], sorted(merged))


class LongQuestionClickTest(unittest.TestCase):
    """`_click_answers_scrolled`：按屏号滚过去再点，找不到则点 A。"""

    def make(self):
        session, hooks, adb, _clock = make_session()
        session.scroll_index = {"A": 0, "B": 0, "D": 2}
        session.scrolled_down = 0
        session.scrolls = []
        session._scroll_page = lambda w, h, reverse=False: session.scrolls.append(
            reverse)
        return session, hooks, adb

    def test_scrolls_to_letter_screen_then_taps(self):
        session, _hooks, adb = self.make()
        session._find_option = lambda letter, w: (w / 2, 500.0)
        clicked, tapped = set(), {}
        self.assertTrue(session._click_answers_scrolled(
            "D", 600, 1000, clicked, tapped))
        self.assertEqual([(300, 500)], adb.taps)
        self.assertEqual({"D"}, clicked)
        self.assertEqual([False, False], session.scrolls)   # 从第 0 屏下滚两屏

    def test_missing_letter_falls_back_to_a(self):
        session, hooks, adb = self.make()

        def find(letter, w):
            return (w / 2, 100.0) if letter == "A" else None

        session._find_option = find
        clicked, tapped = set(), {}
        self.assertTrue(session._click_answers_scrolled(
            "D", 600, 1000, clicked, tapped))
        self.assertIn("放弃本题，改点 A 提交", hooks.texts())
        self.assertEqual([(300, 100)], adb.taps)    # 只点了兜底的 A
        self.assertEqual({"D"}, clicked)

    def test_stop_before_click_returns_false(self):
        session, _hooks, adb = self.make()
        session._find_option = lambda letter, w: (10.0, 10.0)
        session.stop_event.set()
        self.assertFalse(session._click_answers_scrolled(
            "D", 600, 1000, set(), {}))
        self.assertEqual([], adb.taps)


class AnswerMissTest(unittest.TestCase):
    """同一题连续读不到答案就早停（从 test_ai_bridge.py 迁入）。"""

    def test_first_misses_keep_going(self):
        session, hooks, _adb, _clock = make_session()
        ctx = {"key": "k", "miss": 0}
        for i in range(1, AI_ANSWER_MAX_MISS):
            self.assertFalse(session._note_answer_miss(ctx))
            self.assertFalse(session.stop_event.is_set())
            self.assertIn(f"第 {i} 次", hooks.logs[-1])
        self.assertIn("换问法", hooks.logs[-1])

    def test_limit_stops_automation(self):
        session, hooks, _adb, _clock = make_session()
        ctx = {"key": "k", "miss": AI_ANSWER_MAX_MISS - 1}
        self.assertTrue(session._note_answer_miss(ctx))
        self.assertTrue(session.stop_event.is_set())
        self.assertIn("已自动停止", hooks.logs[-1])


class ShotCallbackTest(unittest.TestCase):
    """`_shot` 的序号口径与 `_save_result_shot` 等“加载中”的兜底。"""

    def make(self, shots):
        return make_session(
            shot_saver=lambda role, frame, index: shots.append((role, index)))

    def test_index_depends_on_role(self):
        shots = []
        session, _hooks, _adb, _clock = self.make(shots)
        session.stats["answered"] = 2
        session._shot("question", FRAME)
        session._shot("result", FRAME)
        session._shot("ai", FRAME)
        self.assertEqual([("question", 3), ("result", 2), ("ai", 3)], shots)

    def test_none_frame_and_no_saver_are_silent(self):
        session, hooks, _adb, _clock = make_session()
        session._shot("question", FRAME)        # 未注入 shot_saver
        shots = []
        session2, _hooks2, _adb2, _clock2 = self.make(shots)
        session2._shot("question", None)        # 帧为空
        self.assertEqual([], shots)
        self.assertEqual([], hooks.logs)

    def test_result_shot_waits_for_loading(self):
        shots = []
        session, hooks, adb, _clock = self.make(shots)
        session.stats["answered"] = 1
        session._snapshot = lambda: (FRAME, [line(10, "下一题")])
        session._save_result_shot(FRAME, [line(10, "加载中…")])
        self.assertEqual([("result", 1)], shots)
        # 重新截来的那一屏已没有“加载中”，第二次直接存
        self.assertEqual([], [m for m in hooks.logs if "失败" in m])

    def test_saver_failure_does_not_raise(self):
        def boom(role, frame, index):
            raise OSError("磁盘满")

        session, hooks, _adb, _clock = make_session(shot_saver=boom)
        session._shot("question", FRAME)        # 不应抛异常
        self.assertTrue(any("截图保存失败" in m for m in hooks.logs))


class FindOptionTest(unittest.TestCase):
    """`core.vision.Vision.find_option`：长题滚到某一屏后按字母定位。"""

    @staticmethod
    def spans(y, text, x0=0, x1=200):
        return ([[x0, y], [x1, y], [x1, y + 20], [x0, y + 20]], text)

    def test_prefers_letter_band_and_topmost(self):
        lines = [self.spans(300, "A. 甲", 0, 80),   # 竖带内的前缀框
                 self.spans(500, "B. 乙", 0, 80),
                 self.spans(700, "A 选项正文恰好以 A 开头", 300, 900)]
        pos = Vision().find_option("A", lines, 600)
        self.assertEqual((300.0, 310.0), pos)

    def test_accepts_missing_separator(self):
        pos = Vision().find_option("C", [self.spans(400, "C", 0, 40)], 600)
        self.assertEqual((300.0, 410.0), pos)

    def test_returns_none_when_absent(self):
        self.assertIsNone(Vision().find_option(
            "D", [self.spans(300, "A. 甲", 0, 80)], 600))


class RunGateTest(unittest.TestCase):
    """`ready` 闸门与外壳共用的停止信号。"""

    def test_ready_false_skips_whole_run(self):
        session, hooks, adb, _clock = make_session(ready=lambda: False)
        self.assertEqual(0, session.run(max_rounds=3))
        self.assertEqual(0, adb.screencaps)
        self.assertIn("本次共完成 0 题", hooks.texts())

    def test_shared_stop_event_stops_run(self):
        event = threading.Event()
        session, hooks, adb, _clock = make_session(stop_event=event)
        event.set()
        self.assertEqual(0, session.run(max_rounds=3))
        self.assertEqual(0, adb.screencaps)
        self.assertEqual(0, hooks.frames.__len__())

    def test_snapshot_returns_none_when_screencap_fails(self):
        session, _hooks, adb, _clock = make_session()
        adb.fail_screencaps = 1
        self.assertEqual((None, None), session._snapshot())


if __name__ == "__main__":
    unittest.main()
