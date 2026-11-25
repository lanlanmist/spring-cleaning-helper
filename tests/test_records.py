# -*- coding: utf-8 -*-
"""答题页与判分页的拼接：_record_result / _finish_export 两条粘合逻辑。

判分页只读得到正确答案，题干要由答题页先存；这里用一个只剩相关属性的假
App 跑这段逻辑，不启动线程、不碰 adb。
"""

import os
import shutil
import tempfile
import types
import unittest

import numpy as np

from automation import AutomationMixin
from core.exporter import MD_NAME, SessionExporter
from vision import VisionMixin


class FakeApp(AutomationMixin, VisionMixin):
    def __init__(self, run_dir, save_shots=False):
        self.logs = []
        self.stats = {"answered": 0}
        self._run_dir = run_dir
        self._shot_dir = None
        if save_shots:
            self._shot_dir = os.path.join(run_dir, "截图")
            os.makedirs(self._shot_dir, exist_ok=True)
        self._exporter = SessionExporter(run_dir, on_warn=self.logs.append)
        self._pending_record = None

    def log(self, msg):
        self.logs.append(msg)


class RecordResultTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="records_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def read_md(self):
        with open(os.path.join(self.dir, MD_NAME), encoding="utf-8") as f:
            return f.read()

    def test_pending_merged_with_correct(self):
        app = FakeApp(self.dir)
        app.stats["answered"] = 1
        app._pending_record = {"time": "10:00:01",
                               "question": "[多选题] 题干正文",
                               "options": {"A": "甲", "B": "乙"}}
        app._record_result("A,B")
        record = app._exporter.records[0]
        self.assertEqual(record["index"], 1)
        self.assertEqual(record["qtype"], "多选题")
        self.assertEqual(record["question"], "题干正文")
        self.assertEqual(record["correct"], "A,B")
        self.assertIsNone(app._pending_record)   # 消费后清空，避免错配下一题

    def test_missing_pending_still_writes_row(self):
        """判分页到达时没有答题页记录（中途启动等）：照写一行，题干留占位。"""
        app = FakeApp(self.dir)
        app.stats["answered"] = 1
        app._record_result("C")
        self.assertEqual(app._exporter.count, 1)
        self.assertEqual(app._exporter.records[0]["correct"], "C")
        self.assertIn("未采集到答题页内容", self.read_md())

    def test_missing_correct_kept_empty(self):
        app = FakeApp(self.dir)
        app.stats["answered"] = 1
        app._pending_record = {"time": "10:00:02", "question": "单选题干",
                               "options": {"A": "甲"}}
        app._record_result("")
        self.assertEqual(app._exporter.records[0]["correct"], "")
        self.assertIn("未识别到正确答案", self.read_md())

    def test_export_failure_does_not_raise(self):
        """导出异常只记日志：答题流程不能因为写盘失败而中断。"""
        app = FakeApp(self.dir)

        def boom(record):
            raise OSError("磁盘满")

        app._exporter.add = boom
        app.stats["answered"] = 1
        app._pending_record = {"question": "题干"}
        app._record_result("A")            # 不应抛异常
        self.assertTrue(any("写入失败" in m for m in app.logs))


class FinishExportTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="finish_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_empty_batch_removes_dirs(self):
        app = FakeApp(self.dir, save_shots=True)
        app._finish_export()
        self.assertFalse(os.path.exists(self.dir))       # 截图子目录一并清掉
        self.assertEqual(2, sum("已清理空目录" in m for m in app.logs))

    def test_non_empty_dir_is_kept(self):
        """目录里有别的东西（例如手工放的文件）时一律保留。"""
        app = FakeApp(self.dir, save_shots=True)
        with open(os.path.join(self.dir, "笔记.txt"), "w", encoding="utf-8") as f:
            f.write("x")
        app._finish_export()
        self.assertTrue(os.path.isdir(self.dir))
        self.assertTrue(any("已保留" in m for m in app.logs))

    def test_batch_with_records(self):
        app = FakeApp(self.dir)
        app.stats["answered"] = 1
        app._pending_record = {"question": "题干"}
        app._record_result("A")
        app._finish_export()
        self.assertTrue(os.path.isfile(os.path.join(self.dir, MD_NAME)))
        self.assertTrue(any("已保存" in m for m in app.logs))
        self.assertIsNone(app._exporter)     # 收尾后不再持有，防止重复 finalize


class RevealAnswerTest(unittest.TestCase):
    """判分页答案被切在屏幕下沿外时（真机 006/008），补一次下滚再读。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="reveal_")
        self.frame = np.zeros((200, 100, 3), dtype=np.uint8)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, lines):
        app = FakeApp(self.dir)
        app.cfg = types.SimpleNamespace(scroll_settle_ms=0)
        app.scrolls = []
        app._scroll_page = lambda w, h, reverse=False: app.scrolls.append((w, h))
        app._screenshot_ocr = lambda: (self.frame, lines)
        app._interruptible_sleep = lambda s: False
        return app

    def test_scrolls_once_when_answer_missing(self):
        app = self.make([([[0, 0], [90, 0], [90, 20], [0, 20]], "正确答案：B")])
        frame, _lines, correct = app._reveal_correct_answer(self.frame, [], None)
        self.assertEqual("B", correct)
        self.assertEqual(1, len(app.scrolls))
        self.assertTrue(any("滚动后读到正确答案" in m for m in app.logs))
        self.assertIs(frame, self.frame)        # 截图用滚动后的那一屏

    def test_no_scroll_when_answer_known(self):
        app = self.make([])
        _frame, _lines, correct = app._reveal_correct_answer(self.frame, [], "A")
        self.assertEqual("A", correct)
        self.assertEqual([], app.scrolls)

    def test_missing_frame_is_noop(self):
        app = self.make([])
        _frame, _lines, correct = app._reveal_correct_answer(None, [], None)
        self.assertIsNone(correct)
        self.assertEqual([], app.scrolls)


if __name__ == "__main__":
    unittest.main()
