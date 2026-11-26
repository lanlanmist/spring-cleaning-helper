# -*- coding: utf-8 -*-
"""外部 AI 侧的外壳接口：薄壳委托。

S4.3 起“发题 / 滚动 / 提纯”全在 `core.aibridge.AiBridge`，S4.4 起“一题问
一次 AI”的编排在 `AiAnswerSource`（两者的测试见 `test_aibridge_core.py`）。
这里只钉外壳委托这一件事：标定坐标与 AI 页面 ROI 是否传对、AiBridge 实例
是否只建一个、未标定时是否直接放弃。

截图命名与 `_note_answer_miss` 已随 S4.4 / S4.5 搬到 core：前者见
`test_question_shot.py`（`core.app.RunWorkspace`），后者见 `test_session_flow.py`。
"""

import threading
import types
import unittest
from unittest import mock

import numpy as np

import core.aibridge as ai_module
from ai_bridge import AiBridgeMixin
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


if __name__ == "__main__":
    unittest.main()
