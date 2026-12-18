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
from core import codeblock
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
    """同一题连续读不到答案就不再重发（从 test_ai_bridge.py 迁入）。

    S12 起这里只负责计数与报告：收工还是换科目由调用方决定
    （`tests/test_session_supermode.AnswerMissSkipTest` 测接线那半边）。
    """

    def test_first_misses_keep_going(self):
        session, hooks, _adb, _clock = make_session()
        ctx = {"key": "k", "miss": 0}
        for i in range(1, AI_ANSWER_MAX_MISS):
            self.assertFalse(session._note_answer_miss(ctx))
            self.assertFalse(session.stop_event.is_set())
            self.assertIn(f"第 {i} 次", hooks.logs[-1])
        self.assertIn("换问法", hooks.logs[-1])

    def test_limit_only_reports_and_leaves_the_stop_to_the_caller(self):
        session, _hooks, _adb, _clock = make_session()
        ctx = {"key": "k", "miss": AI_ANSWER_MAX_MISS - 1}
        self.assertTrue(session._note_answer_miss(ctx))
        self.assertFalse(session.stop_event.is_set(),
                         "S12：到次数只报告，不再自作主张停机")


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


class GrabCodeBlocksTest(unittest.TestCase):
    """S6b-4：题干代码块靠题目自带的「复制」按钮取回被屏幕右缘裁掉的原文。

    真机 2026-11-27：代码块里只有 `SELECT * FROM employees WHERE salary`，
    后面的 `> 10000;` 被屏幕裁掉了，豆包因此答“题目不完整”。点一下代码块
    右上角的「复制」，手机剪贴板就有完整原文，scrcpy 会把它同步到电脑。
    """

    QUESTION = "执行以下SQL语句，查询结果将是什么？"
    OPTIONS = {"A": {"text": "甲", "pos": (10.0, 300.0)},
               "B": {"text": "乙", "pos": (10.0, 400.0)},
               "C": {"text": "丙", "pos": (10.0, 500.0)},
               "D": {"text": "丁", "pos": (10.0, 600.0)}}
    FULL_CODE = "SELECT * FROM employees WHERE salary > 10000;"

    def make(self, lines, values, write=True):
        sent = []
        written = []
        session, hooks, adb, _clock = make_session(
            ocr=lambda frame: lines,
            clipboard=lambda: next(values, ""),
            clipboard_write=lambda text: (written.append(text), write)[1],
            answerer=lambda q, o, miss=0: (sent.append(q), "B")[1])
        session._parse_page = lambda frame, ocr_lines: (self.QUESTION,
                                                        self.OPTIONS)
        session._wait_and_submit = lambda seconds: True
        return session, hooks, adb, sent, written

    def test_taps_copy_button_and_sends_full_code(self):
        lines = [line(100, "复制", x=300)]
        session, hooks, adb, sent, written = self.make(
            lines, iter([codeblock.SENTINEL, codeblock.SENTINEL,
                         self.FULL_CODE]))
        self.assertTrue(session._handle_question(FRAME, lines))
        self.assertEqual([(400, 110)], adb.taps[:1], "先点代码块的复制按钮")
        self.assertEqual([codeblock.SENTINEL], written, "点之前先置哨兵")
        self.assertEqual(1, len(sent))
        self.assertIn("> 10000;", sent[0])
        self.assertIn(codeblock.CODE_NOTE, sent[0])
        self.assertIn("已取回 1 段代码块原文", hooks.texts())

    def test_unchanged_clipboard_keeps_ocr_text(self):
        """点了但剪贴板一直没变（scrcpy 没跑）：照旧发 OCR 原文，不卡住本题。"""
        lines = [line(100, "复制", x=300)]
        session, hooks, adb, sent, _written = self.make(
            lines, iter([codeblock.SENTINEL] * 40))
        self.assertTrue(session._handle_question(FRAME, lines))
        self.assertEqual([(400, 110)], adb.taps[:1])
        self.assertEqual(self.QUESTION, sent[0])
        self.assertIn("电脑剪贴板却没有变化", hooks.texts())

    def test_falls_back_to_old_clipboard_when_marking_fails(self):
        """写不进剪贴板时退回“比对旧内容”，照样能取回代码。"""
        lines = [line(100, "复制", x=300)]
        session, _hooks, _adb, sent, written = self.make(
            lines, iter(["旧内容", self.FULL_CODE]), write=False)
        session._handle_question(FRAME, lines)
        self.assertEqual([codeblock.SENTINEL], written, "试图置哨兵但失败了")
        self.assertIn("> 10000;", sent[0])

    def test_copy_word_in_question_text_is_not_tapped(self):
        """题干正文里的“复制”不是按钮，不能乱点。"""
        lines = [line(100, "点击复制按钮", x=300)]
        session, _hooks, adb, sent, written = self.make(lines, iter(["旧内容"]))
        session._handle_question(FRAME, lines)
        self.assertNotIn((400, 110), adb.taps)
        self.assertEqual([], written)
        self.assertEqual(self.QUESTION, sent[0])

    def test_stop_before_copy_skips_tapping(self):
        lines = [line(100, "复制", x=300)]
        session, _hooks, _adb, _sent, _written = self.make(lines,
                                                           iter(["旧内容"]))
        session.stop_event.set()
        self.assertEqual([], session._grab_code_blocks(lines, 600))


if __name__ == "__main__":
    unittest.main()
