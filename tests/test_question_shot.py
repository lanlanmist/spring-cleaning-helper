# -*- coding: utf-8 -*-
"""取证辅助：题目页截图落盘与「本页 OCR 耗时」日志后缀。

两件事都不碰 adb / Tk，用一个只剩 _shot_dir、stats、log 的假 App 直接跑。
"""

import glob
import os
import shutil
import tempfile
import unittest

import numpy as np

from core.vision import Vision
from vision import VisionMixin


class FakeVision(VisionMixin):
    def __init__(self, shot_dir):
        self.logs = []
        self.stats = {"answered": 2}
        self._shot_dir = shot_dir

    def log(self, msg):
        self.logs.append(msg)


class QuestionShotTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="qshot_")
        self.frame = np.zeros((32, 32, 3), dtype=np.uint8)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_saved_with_q_prefix(self):
        app = FakeVision(self.dir)
        app._save_question_shot(self.frame)
        names = [os.path.basename(p) for p in glob.glob(os.path.join(self.dir, "*.png"))]
        self.assertEqual(1, len(names))
        # 已答 2 题 → 正在答第 3 题；q 前缀与判分截图的序号区分
        self.assertTrue(names[0].startswith("q003_"), names[0])
        self.assertTrue(any("题目截图已保存" in m for m in app.logs))

    def test_disabled_does_nothing(self):
        app = FakeVision(None)
        app._save_question_shot(self.frame)
        self.assertEqual([], app.logs)
        self.assertEqual([], glob.glob(os.path.join(self.dir, "*.png")))

    def test_none_frame_skipped(self):
        app = FakeVision(self.dir)
        app._save_question_shot(None)
        self.assertEqual([], app.logs)

    def test_save_failure_logged(self):
        app = FakeVision(os.path.join(self.dir, "不存在"))
        app._save_question_shot(self.frame)
        self.assertTrue(any("题目截图保存失败" in m for m in app.logs))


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
