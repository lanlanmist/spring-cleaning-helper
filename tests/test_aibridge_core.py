# -*- coding: utf-8 -*-
"""S4.3：`core.aibridge.AiBridge` —— 发题、滚动、提纯答案，全在内存里核对。

外部依赖只剩 `DesktopDriver` 的六个动作与一个 `ocr` 回调：桌面换成
`FakeDesktop`（记录剪贴板 / 点击 / 滚动），OCR 换成固定行表，于是
“AI 页面长什么样”可以精确构造——真机难复现的“裸字母只在气泡下方”
“答案行混进 E 这种非选项字母”“整页一个字都没认出”都能直接摆出来。
"""

import types
import unittest
from unittest import mock

import numpy as np

import core.aibridge as ai_module
from config import (AI_RETRY_TIP, AI_SCROLL_CLICKS, AI_SCROLL_UNITS)
from core.aibridge import (AiAnswerSource, AiBridge, DesktopDriver,
                           PyAutoGuiDesktop)
from tests.fakes import FakeClock, FakeDesktop, RecordingHooks

PROMPT = "请给出答案。单选给出一个大写字母选项"
FRAME = np.zeros((300, 200, 3), dtype=np.uint8)
ROI = (0, 0, 100, 100)


def cfg(**over):
    values = dict(prompt=PROMPT, scroll_settle_ms=0, auto_scroll=False,
                  ai_wait_ms=0)
    values.update(over)
    return types.SimpleNamespace(**values)


def line(y, text, x0=0, x1=200):
    return ([[x0, y], [x1, y], [x1, y + 20], [x0, y + 20]], text)


def make(ocr=None, desktop=None, hooks=None, config=None, **kwargs):
    kwargs.setdefault("waiter", lambda seconds: False)
    return AiBridge(config or cfg(), hooks=hooks,
                    driver=desktop or FakeDesktop(FRAME),
                    ocr=ocr or (lambda frame: []), **kwargs)


class SendQuestionTest(unittest.TestCase):

    def test_prompt_and_text_go_to_clipboard(self):
        desktop = FakeDesktop()
        make(desktop=desktop).send_question("题干正文", (10, 10), (20, 20))
        self.assertEqual([f"{PROMPT}\n题干正文"], desktop.copied)
        self.assertEqual([(10, 10), (20, 20)], desktop.clicks)
        self.assertEqual([("ctrl", "v")], desktop.hotkeys)

    def test_tip_is_appended_and_reported(self):
        hooks = RecordingHooks()
        desktop = FakeDesktop()
        make(desktop=desktop, hooks=hooks).send_question(
            "题干", (1, 2), (3, 4), tip=AI_RETRY_TIP)
        self.assertTrue(desktop.copied[0].endswith(AI_RETRY_TIP))
        self.assertIn("换问法", hooks.texts())

    def test_plain_send_logs_period(self):
        hooks = RecordingHooks()
        make(hooks=hooks).send_question("题干", (1, 2), (3, 4))
        self.assertIn("题目已发送给外部 AI。", hooks.texts())


class ScrollTest(unittest.TestCase):

    def test_scrolls_configured_clicks_then_waits(self):
        hooks = RecordingHooks()
        desktop = FakeDesktop()
        stopped = make(desktop=desktop, hooks=hooks,
                       config=cfg(scroll_settle_ms=250)).scroll_to_bottom((5, 6))
        self.assertFalse(stopped)
        self.assertEqual([(5, 6, 0.2)], desktop.moves)
        self.assertEqual([(-AI_SCROLL_UNITS, 5, 6)] * AI_SCROLL_CLICKS,
                         desktop.scrolls)
        self.assertIn("已滚动 AI 对话区到页末，等待 250ms", hooks.texts())

    def test_stop_breaks_before_scrolling(self):
        desktop = FakeDesktop()
        stopped = make(desktop=desktop, should_stop=lambda: True)\
            .scroll_to_bottom((5, 6))
        self.assertTrue(stopped)
        self.assertEqual([], desktop.scrolls, "已要求停止就别再滚了")


class GrabTest(unittest.TestCase):

    def test_uncalibrated_roi_never_grabs(self):
        desktop = FakeDesktop(FRAME)
        self.assertIsNone(make(desktop=desktop).grab_page(None))
        self.assertEqual([], desktop.grabs)

    def test_roi_is_rounded_to_int(self):
        desktop = FakeDesktop(FRAME)
        self.assertIs(FRAME, make(desktop=desktop).grab_page(
            (0.5, 0.9, 100.2, 100.8)))
        self.assertEqual([(0, 0, 100, 100)], desktop.grabs)


class ReadAnswerTest(unittest.TestCase):

    def read(self, lines, valid=None, dump=False, hooks=None, saver=None,
             desktop=None):
        bridge = make(ocr=lambda frame: lines, hooks=hooks,
                      desktop=desktop, shot_saver=saver)
        return bridge.read_answer(valid, ROI, dump)

    def test_takes_first_answer_row_below_bubble(self):
        hooks = RecordingHooks()
        lines = [line(100, PROMPT + "今天这道题"),
                 line(140, "A. 选项一"), line(180, "B. 选项二"),
                 line(240, "C")]
        self.assertEqual("C", self.read(lines, {"A", "B", "C", "D"},
                                        hooks=hooks))
        self.assertIn("AI 页面答案行原文：C", hooks.texts())

    def test_bubble_offscreen_takes_bottom_row(self):
        hooks = RecordingHooks()
        lines = [line(100, "A"), line(400, "B")]
        self.assertEqual("B", self.read(lines, {"A", "B"}, hooks=hooks))
        self.assertIn("题目气泡不在画面内，取页面最下方答案行：B", hooks.texts())

    def test_extra_letter_falls_back_to_intersection(self):
        """“A,E” 严格轮当干扰跳过，宽松轮取交集并说明。"""
        hooks = RecordingHooks()
        self.assertEqual("A", self.read([line(100, "A,E")],
                                        {"A", "B", "C", "D"}, hooks=hooks))
        self.assertIn("宽松取交集：A", hooks.texts())

    def test_english_word_is_not_an_answer(self):
        hooks = RecordingHooks()
        self.assertIsNone(self.read([line(100, "Git"), line(200, "final")],
                                    {"A", "B", "C", "D"}, hooks=hooks))

    def test_no_frame_never_calls_ocr(self):
        calls = []
        bridge = make(ocr=lambda frame: calls.append(1) or [],
                      desktop=FakeDesktop())
        self.assertIsNone(bridge.read_answer({"A"}, ROI))
        self.assertEqual([], calls)

    def test_empty_page_dumps_shot(self):
        saved = []
        hooks = RecordingHooks()
        self.assertIsNone(self.read([], {"A"}, dump=True, hooks=hooks,
                                    saver=saved.append))
        self.assertEqual([FRAME], saved)
        self.assertIn("未识别到任何文本", hooks.texts())

    def test_failure_dumps_shot_and_text(self):
        saved = []
        hooks = RecordingHooks()
        self.assertIsNone(self.read([line(100, "今天的天气")], {"A"},
                                    dump=True, hooks=hooks, saver=saved.append))
        self.assertEqual([FRAME], saved)
        self.assertIn("OCR 行转储", hooks.texts())
        self.assertIn("今天的天气", hooks.texts())

    def test_dump_without_saver_stays_silent(self):
        hooks = RecordingHooks()
        self.assertIsNone(self.read([line(100, "今天的天气")], {"A"},
                                    dump=True, hooks=hooks))
        self.assertNotIn("截图", hooks.texts())


class WaitAnswerTest(unittest.TestCase):

    def test_stop_skips_scan(self):
        calls = []
        bridge = make(ocr=lambda frame: calls.append(1) or [],
                      should_stop=lambda: True)
        self.assertIsNone(bridge.wait_answer({"A"}, ROI))
        self.assertEqual([], calls, "已要求停止就不该再看一眼")

    def test_gives_up_and_dumps(self):
        calls = []
        bridge = make()
        bridge.read_answer = lambda valid, roi=None, dump=False: \
            calls.append(dump) or None
        with mock.patch.object(ai_module, "AI_ANSWER_RETRY_S", 0):
            self.assertIsNone(bridge.wait_answer({"A"}, ROI))
        self.assertEqual([False, True], calls, "失败后补一次带转储的识别")

    def test_retry_success_is_reported(self):
        hooks = RecordingHooks()
        clock = FakeClock()
        rows = iter([None, "C"])
        bridge = make(hooks=hooks, waiter=lambda seconds: clock.advance(seconds),
                      clock=clock.now)
        bridge.read_answer = lambda valid, roi=None, dump=False: next(rows)
        self.assertEqual("C", bridge.wait_answer({"C"}, ROI))
        self.assertIn("答案在第 2 次重试识别中出现", hooks.texts())

    def test_auto_scroll_before_each_retry(self):
        clock = FakeClock()
        desktop = FakeDesktop(FRAME)
        rows = iter([None, None, "B"])
        bridge = make(desktop=desktop, config=cfg(auto_scroll=True),
                      waiter=lambda seconds: clock.advance(seconds),
                      clock=clock.now)
        bridge.read_answer = lambda valid, roi=None, dump=False: next(rows)
        self.assertEqual("B", bridge.wait_answer({"B"}, ROI, scroll_pos=(5, 6)))
        self.assertEqual(AI_SCROLL_CLICKS * 2, len(desktop.scrolls),
                         "两次失败各滚一轮，第三次读到了")

    def test_stop_during_wait_returns_none(self):
        clock = FakeClock()
        bridge = make(should_stop=lambda: clock.t >= 1.0,
                      waiter=lambda seconds: clock.advance(seconds),
                      clock=clock.now)
        bridge.read_answer = lambda valid, roi=None, dump=False: None
        self.assertIsNone(bridge.wait_answer({"A"}, ROI))


class AiAnswerSourceTest(unittest.TestCase):
    """S4.4：把“一题问一次 AI”编成 answerer 的那层。"""

    def make(self, **cfg_over):
        clock = FakeClock()
        desktop = FakeDesktop()
        hooks = RecordingHooks()
        config = cfg(**cfg_over)
        bridge = AiBridge(config, hooks=hooks, driver=desktop,
                          ocr=lambda frame: [],
                          waiter=lambda seconds: clock.advance(seconds),
                          clock=clock.now, should_stop=lambda: False)
        source = AiAnswerSource(bridge, config, roi=ROI, input_pos=(10, 10),
                                send_pos=(20, 20), scroll_pos=(5, 6),
                                hooks=hooks)
        return source, bridge, desktop, hooks, clock

    def test_sends_question_with_option_lines(self):
        source, bridge, desktop, _hooks, _clock = self.make()
        bridge.wait_answer = lambda valid, roi=None, scroll_pos=None: "B"
        answer = source("题干正文", {"A": {"text": "甲"},
                                    "B": {"text": "乙"}})
        self.assertEqual("B", answer)
        self.assertEqual([f"{PROMPT}\n题干正文\nA. 甲\nB. 乙"], desktop.copied)
        self.assertEqual([(10, 10), (20, 20)], desktop.clicks)

    def test_miss_switches_to_retry_wording(self):
        source, bridge, desktop, _hooks, _clock = self.make()
        bridge.wait_answer = lambda valid, roi=None, scroll_pos=None: "C"
        source("题干", {"A": {"text": "甲"}}, miss=1)
        self.assertTrue(desktop.copied[0].endswith(AI_RETRY_TIP))

    def test_waits_ai_wait_ms_then_reads(self):
        source, bridge, _desktop, _hooks, clock = self.make(ai_wait_ms=250)
        seen = {}

        def read(valid, roi=None, scroll_pos=None):
            seen["valid"] = valid
            seen["roi"] = roi
            seen["scroll_pos"] = scroll_pos
            return "A"

        bridge.wait_answer = read
        self.assertEqual("A", source("题干", {"A": {"text": "甲"}}))
        # 发送本身的两次 SEND_SETTLE_S（点输入框 / 粘贴） + ai_wait_ms
        self.assertAlmostEqual(0.25 + 2 * ai_module.SEND_SETTLE_S, clock.slept)
        self.assertEqual({"A"}, seen["valid"])
        self.assertEqual(ROI, seen["roi"])
        self.assertEqual((5, 6), seen["scroll_pos"])

    def test_auto_scroll_runs_before_reading(self):
        source, bridge, desktop, _hooks, _clock = self.make(
            ai_wait_ms=0, auto_scroll=True)
        bridge.wait_answer = lambda valid, roi=None, scroll_pos=None: "A"
        source("题干", {"A": {"text": "甲"}})
        self.assertEqual(AI_SCROLL_CLICKS, len(desktop.scrolls))

    def test_auto_scroll_skipped_without_position(self):
        source, bridge, desktop, _hooks, _clock = self.make(
            ai_wait_ms=0, auto_scroll=True)
        source.scroll_pos = None
        bridge.wait_answer = lambda valid, roi=None, scroll_pos=None: "A"
        source("题干", {"A": {"text": "甲"}})
        self.assertEqual([], desktop.scrolls)

    def test_stop_during_wait_returns_none(self):
        source, bridge, _desktop, _hooks, _clock = self.make()
        bridge._waiter = lambda seconds: True       # 一睡下就被要求停止
        called = []
        bridge.wait_answer = lambda *args, **kwargs: called.append(1) or "A"
        self.assertIsNone(source("题干", {"A": {"text": "甲"}}))
        self.assertEqual([], called, "停止后不再读答案")


class DriverContractTest(unittest.TestCase):

    def test_base_driver_is_abstract(self):
        driver = DesktopDriver()
        calls = (lambda: driver.copy("x"),
                 lambda: driver.click(0, 0),
                 lambda: driver.hotkey("ctrl", "v"),
                 lambda: driver.move_to(0, 0),
                 lambda: driver.scroll(-1, 0, 0),
                 lambda: driver.grab((0, 0, 1, 1)))
        for call in calls:
            with self.assertRaises(NotImplementedError):
                call()

    def test_pyautogui_driver_implements_contract(self):
        self.assertTrue(issubclass(PyAutoGuiDesktop, DesktopDriver))
        for name in ("copy", "click", "hotkey", "move_to", "scroll", "grab"):
            self.assertIsNot(getattr(PyAutoGuiDesktop, name),
                             getattr(DesktopDriver, name), name)


if __name__ == "__main__":
    unittest.main()
