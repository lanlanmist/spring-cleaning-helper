# -*- coding: utf-8 -*-
"""取证截图落盘：三种 role 的前缀、序号与失败日志。

S4.4 起“什么时候该存图”由 `core.session.Session` 决定；S4.5 起命名与落盘
也搬进了 `core.app.RunWorkspace`（原先在 `automation.AutomationMixin`）。
这里只拿一个带日志口的 workspace 直接跑落盘那半边。
"""

import glob
import os
import shutil
import tempfile
import unittest

import numpy as np

from core.app import RunWorkspace
from core.session import SHOT_AI, SHOT_QUESTION, SHOT_RESULT
from core.vision import Vision


def make_workspace(shot_dir, answered=2):
    logs = []
    ws = RunWorkspace(shot_dir=shot_dir, log=logs.append)
    return ws, logs, {"answered": answered}


class ShotNamingTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="qshot_")
        self.frame = np.zeros((32, 32, 3), dtype=np.uint8)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def names(self):
        return [os.path.basename(p)
                for p in glob.glob(os.path.join(self.dir, "*.png"))]

    def test_question_has_q_prefix(self):
        ws, logs, _ = make_workspace(self.dir)
        ws.save_shot(SHOT_QUESTION, self.frame, 3)
        names = self.names()
        self.assertEqual(1, len(names))
        # 已答 2 题 → 正在答第 3 题；q 前缀与判分截图的序号区分
        self.assertTrue(names[0].startswith("q003_"), names[0])
        self.assertTrue(any("题目截图已保存" in m for m in logs))

    def test_result_has_no_prefix(self):
        ws, logs, _ = make_workspace(self.dir)
        ws.save_shot(SHOT_RESULT, self.frame, 2)
        names = self.names()
        self.assertEqual(1, len(names))
        self.assertTrue(names[0].startswith("002_"), names[0])
        self.assertTrue(any("判分截图已保存" in m for m in logs))

    def test_ai_page_has_ai_prefix(self):
        ws, logs, stats = make_workspace(self.dir)
        ws.ai_shot_saver(stats)(self.frame)
        names = self.names()
        self.assertEqual(1, len(names))
        # AI 失败图属于“正在答的那一题”，与题图同一序号口径
        self.assertTrue(names[0].startswith("ai003_"), names[0])
        self.assertTrue(any("AI 页面截图已保存" in m for m in logs))

    def test_disabled_does_nothing(self):
        ws, logs, _ = make_workspace(None)
        ws.save_shot(SHOT_QUESTION, self.frame, 3)
        self.assertEqual([], logs)
        self.assertEqual([], self.names())

    def test_none_frame_skipped(self):
        ws, logs, _ = make_workspace(self.dir)
        ws.save_shot(SHOT_QUESTION, None, 3)
        self.assertEqual([], logs)

    def test_save_failure_logged(self):
        ws, logs, _ = make_workspace(os.path.join(self.dir, "不存在"))
        ws.save_shot(SHOT_QUESTION, self.frame, 3)
        self.assertTrue(any("题目截图保存失败" in m for m in logs))


class OcrNoteTest(unittest.TestCase):
    """「本页 OCR 耗时」后缀（S4.2 起归 core.vision.Vision 管）。"""

    def test_cold_run(self):
        view = Vision()
        view.last = (1234.6, False)
        self.assertEqual("，耗时 1235ms", view.ocr_note())

    def test_cache_hit(self):
        view = Vision()
        view.last = (0.0, True)
        self.assertEqual("，耗时 0ms（帧缓存）", view.ocr_note())

    def test_never_ocr(self):
        self.assertEqual("", Vision().ocr_note())


if __name__ == "__main__":
    unittest.main()
