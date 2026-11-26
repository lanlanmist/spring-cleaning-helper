# -*- coding: utf-8 -*-
"""外部 AI 侧的外壳接口：薄壳委托 + 连续失败早停。

S4.3 起“发题 / 滚动 / 提纯”全在 `core.aibridge.AiBridge`（测试见
`test_aibridge_core.py`）。这里只钉两件留在外壳里的事：

- `AiBridgeMixin` 委托时把标定坐标与 AI 页面 ROI 传对，且只建一个实例；
- `_save_ai_page_shot` 按 `answered+1` 命名、目录未配置时静默。

以及不属于本拍的 `_note_answer_miss`（AutomationMixin，S4.4 再搬）。
"""

import os
import shutil
import tempfile
import threading
import types
import unittest
from unittest import mock

import numpy as np

import core.aibridge as ai_module
from ai_bridge import AiBridgeMixin
from automation import AutomationMixin
from config import AI_ANSWER_MAX_MISS
from tests.fakes import FakeDesktop

PROMPT = "请给出答案。单选给出一个大写字母选项"


def line(y, text):
    return ([[0, y], [200, y], [200, y + 20], [0, y + 20]], text)


class FakeAi(AiBridgeMixin):

    def __init__(self):
        self.logs = []
        self.cfg = types.SimpleNamespace(prompt=PROMPT, scroll_settle_ms=0,
                                         auto_scroll=False)
        self.stop_event = threading.Event()
        self.ai_page_roi = (0, 0, 100, 100)
        self.ai_input_pos = (10, 10)
        self.ai_send_pos = (20, 20)
        self.scroll_pos = None
        self.stats = {"answered": 0}
        self._shot_dir = None
        self._desktop = FakeDesktop()

    def log(self, msg):
        self.logs.append(msg)

    def _interruptible_sleep(self, seconds):
        return self.stop_event.is_set()


class ShellDelegateTest(unittest.TestCase):

    def test_send_uses_calibrated_positions(self):
        app = FakeAi()
        app._send_question_to_ai("题干正文")
        self.assertEqual([f"{PROMPT}\n题干正文"], app._desktop.copied)
        self.assertEqual([(10, 10), (20, 20)], app._desktop.clicks)
        self.assertIn("题目已发送给外部 AI。", app.logs)

    def test_read_answer_passes_page_roi(self):
        app = FakeAi()
        app._desktop = FakeDesktop(np.full((20, 30, 3), 255, dtype=np.uint8))
        with mock.patch.object(ai_module, "page_ocr",
                               lambda frame: [line(100, "C")]):
            self.assertEqual("C", app._read_ai_answer({"A", "B", "C", "D"}))
        self.assertEqual([(0, 0, 100, 100)], app._desktop.grabs)

    def test_single_bridge_instance_is_reused(self):
        app = FakeAi()
        first = app._ai_bridge()
        self.assertIs(first, app._ai_bridge())

    def test_uncalibrated_page_returns_none(self):
        app = FakeAi()
        app.ai_page_roi = None
        self.assertIsNone(app._grab_ai_page())


class SaveAiPageShotTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ai_page_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_names_by_answered_plus_one(self):
        app = FakeAi()
        app._shot_dir = self.dir
        app.stats["answered"] = 2
        app._save_ai_page_shot(np.full((20, 30, 3), 255, dtype=np.uint8))
        names = os.listdir(self.dir)
        self.assertEqual(1, len(names))
        self.assertTrue(names[0].startswith("ai003_"), names[0])
        self.assertTrue(any("AI 页面截图已保存" in msg for msg in app.logs))

    def test_no_shot_dir_keeps_silent(self):
        app = FakeAi()
        app.stats["answered"] = 1
        app._save_ai_page_shot(np.full((20, 30, 3), 255, dtype=np.uint8))
        self.assertFalse(any("截图" in msg for msg in app.logs))


class NoteAnswerMissTest(unittest.TestCase):
    """同一题连续读不到答案就早停（S4.4 搬进 core，这里先钉住现状）。"""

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
