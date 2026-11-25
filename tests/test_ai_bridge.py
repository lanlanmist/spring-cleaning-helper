# -*- coding: utf-8 -*-
"""外部 AI 侧的三处补正：换问法重发、失败时存图取证、连续失败早停。

真机 11-25 那道“信创/达梦”：AI 只回了一个裸字母 C，整页 OCR 四轮都没检出
（页面明明写着 C），而每轮都把同一题原样重发，对话越堆越长。这里用假 App
把新逻辑钉住，不启动线程、不碰屏幕。
"""

import os
import shutil
import tempfile
import threading
import types
import unittest
from unittest import mock

import numpy as np

import ai_bridge
from ai_bridge import AiBridgeMixin
from automation import AutomationMixin
from config import AI_ANSWER_MAX_MISS, AI_RETRY_TIP

# 一行既不是选项行、也不是答案行的普通文字（用于触发“读不到答案”的路径）
FAKE_LINES = [([[0, 0], [10, 0], [10, 10], [0, 10]], "今天的天气")]


class FakeAi(AiBridgeMixin):
    def __init__(self, prompt="请给出答案。单选给出一个大写字母选项"):
        self.logs = []
        self.cfg = types.SimpleNamespace(prompt=prompt, auto_scroll=False)
        self.stop_event = threading.Event()
        self.ai_page_roi = (0, 0, 100, 100)
        self.ai_input_pos = (10, 10)
        self.ai_send_pos = (20, 20)
        self.scroll_pos = None
        self.stats = {"answered": 0}
        self._shot_dir = None
        self.frame = None

    def log(self, msg):
        self.logs.append(msg)

    def _grab_ai_page(self):
        return self.frame

    @staticmethod
    def _box_center(box):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        return sum(xs) / len(xs), sum(ys) / len(ys)

    def _interruptible_sleep(self, seconds):
        return self.stop_event.is_set()


class SendQuestionTest(unittest.TestCase):
    def setUp(self):
        self.app = FakeAi()

    def send(self, tip=None):
        copied = {}
        stubs = mock.Mock()
        stubs.copy = copied.update
        with mock.patch.object(ai_bridge, "pyperclip", types.SimpleNamespace(
                copy=lambda text: copied.update(text=text))), \
             mock.patch.object(ai_bridge, "pyautogui", stubs), \
             mock.patch.object(ai_bridge.time, "sleep", lambda s: None):
            self.app._send_question_to_ai("题干正文", tip)
        return copied["text"]

    def test_plain_send_has_no_tip(self):
        text = self.send()
        self.assertEqual(text, "请给出答案。单选给出一个大写字母选项\n题干正文")
        self.assertNotIn(AI_RETRY_TIP, text)
        self.assertIn("题目已发送给外部 AI。", self.app.logs)

    def test_retry_send_appends_tip(self):
        text = self.send(AI_RETRY_TIP)
        self.assertTrue(text.endswith(AI_RETRY_TIP))
        self.assertIn("换问法", self.app.logs[-1])


class WaitAnswerTest(unittest.TestCase):
    def test_stop_event_skips_extra_scan(self):
        app = FakeAi()
        app.stop_event.set()
        app._read_ai_answer = lambda *a, **kw: None
        self.assertIsNone(app._wait_ai_answer({"A"}))
        self.assertEqual(app.logs, [])                   # 已要求停止就不再多话

    def test_gives_up_after_retries(self):
        app = FakeAi()
        calls = []

        def fake_read(valid_letters=None, dump=False):
            calls.append(dump)
            return None

        app._read_ai_answer = fake_read
        with mock.patch.object(ai_bridge, "AI_ANSWER_RETRY_S", 0):
            self.assertIsNone(app._wait_ai_answer({"A", "B", "C", "D"}))
        self.assertEqual(calls, [False, True])           # 失败后补一次带转储的识别
        self.assertTrue(any("转储" in line for line in app.logs))


class SaveAiPageShotTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ai_page_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_dump_saves_ai_page(self):
        app = FakeAi()
        app._shot_dir = self.dir
        app.stats["answered"] = 2
        app.frame = np.full((20, 30, 3), 255, dtype=np.uint8)
        with mock.patch.object(ai_bridge, "text_lines", lambda _lines: FAKE_LINES):
            app._read_ai_answer({"A"}, dump=True)
        names = os.listdir(self.dir)
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith("ai003_"))
        self.assertTrue(any("AI 页面截图已保存" in line for line in app.logs))

    def test_no_shot_dir_keeps_silent(self):
        app = FakeAi()
        app.stats["answered"] = 1
        app.frame = np.full((20, 30, 3), 255, dtype=np.uint8)
        with mock.patch.object(ai_bridge, "text_lines", lambda _lines: FAKE_LINES):
            app._read_ai_answer({"A"}, dump=True)
        self.assertFalse(any("截图" in line for line in app.logs))

    def test_empty_page_still_saves_shot(self):
        """整页一个字都没认出时也要存图——那才是最需要现场的一类失败。"""
        app = FakeAi()
        app._shot_dir = self.dir
        app.frame = np.full((20, 30, 3), 255, dtype=np.uint8)
        with mock.patch.object(ai_bridge, "text_lines", lambda _lines: []):
            self.assertIsNone(app._read_ai_answer({"A"}, dump=True))
        self.assertEqual(len(os.listdir(self.dir)), 1)
        self.assertIn("未识别到任何文本", app.logs[-1])


class NoteAnswerMissTest(unittest.TestCase):
    def make(self):
        app = AutomationMixin()
        app.logs = []
        app.stop_event = threading.Event()
        app.log = app.logs.append
        return app

    def test_first_misses_keep_going(self):
        app = self.make()
        ctx = {"key": "k", "miss": 0}
        for i in range(1, AI_ANSWER_MAX_MISS):
            self.assertFalse(app._note_answer_miss(ctx))
            self.assertFalse(app.stop_event.is_set())
            self.assertIn(f"第 {i} 次", app.logs[-1])
        self.assertIn("换问法", app.logs[-1])

    def test_limit_stops_automation(self):
        app = self.make()
        ctx = {"key": "k", "miss": AI_ANSWER_MAX_MISS - 1}
        self.assertTrue(app._note_answer_miss(ctx))
        self.assertTrue(app.stop_event.is_set())
        self.assertIn("已自动停止", app.logs[-1])


if __name__ == "__main__":
    unittest.main()
