# -*- coding: utf-8 -*-
"""回填工具：把 md 解析回记录，以及重算答案后的重写行为。

不碰 OCR：recover_one / make_recoverer 用打桩替换，只验证解析与落盘。
"""

import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from core.exporter import MD_NAME, MISSING_CORRECT, MISSING_QUESTION, \
    SessionExporter


def _load_backfill():
    """按文件路径加载回填工具。

    不能用 `from tools import backfill_answers`：那要求 `tools/` 是常规包，
    而根目录的常规包 `tools` 会遮蔽 paddleocr 自带的同名包（paddleocr 内部
    会 `from tools.infer import ...`），导致 OCR 引擎无法导入。所以 tools/
    保持无 `__init__.py` 的命名空间目录，测试按文件路径加载。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "tools", "backfill_answers.py")
    spec = importlib.util.spec_from_file_location("backfill_answers", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("backfill_answers", module)
    spec.loader.exec_module(module)
    return module


bf = _load_backfill()

try:
    from openpyxl import load_workbook
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False


def record(index, question, options=None, correct="", qtype="单选题",
           when="16:48:21"):
    return {"index": index, "time": when, "qtype": qtype,
            "question": question, "options": options or {},
            "correct": correct}


class ParseMdTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="backfill_parse_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def export(self, records):
        exporter = SessionExporter(self.dir)
        for item in records:
            exporter.add(item)
        exporter.finalize()
        return os.path.join(self.dir, MD_NAME)

    def test_round_trip(self):
        path = self.export([record(1, "第一题", {"A": "甲", "B": "乙"}, "B"),
                            record(2, "第二题")])
        created, records = bf.parse_md(path)
        self.assertTrue(created)
        self.assertEqual([r["index"] for r in records], [1, 2])
        self.assertEqual(records[0]["qtype"], "单选题")
        self.assertEqual(records[0]["time"], "16:48:21")
        self.assertEqual(records[0]["question"], "第一题")
        self.assertEqual(records[0]["options"], {"A": "甲", "B": "乙"})
        self.assertEqual(records[0]["correct"], "B")
        self.assertEqual(records[1]["correct"], "")     # 占位文案归空

    def test_missing_file(self):
        self.assertEqual(bf.parse_md(os.path.join(self.dir, "nope.md")),
                         (None, []))

    def test_placeholders(self):
        path = self.export([{"question": "", "correct": ""}])
        _, records = bf.parse_md(path)
        self.assertEqual(records[0]["qtype"], "")       # 「题目」是占位
        self.assertEqual(records[0]["question"], MISSING_QUESTION)
        self.assertEqual(records[0]["correct"], "")

    def test_shot_index(self):
        self.assertEqual(bf.shot_index("001_141429.png"), 1)
        self.assertEqual(bf.shot_index("010_141911.png"), 10)
        self.assertIsNone(bf.shot_index("overlay.png"))


class BackfillTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="backfill_run_")
        exporter = SessionExporter(self.dir)
        exporter.add(record(1, "第一题", {"A": "甲", "B": "乙"}))
        exporter.add(record(2, "第二题"))
        exporter.add(record(3, "第三题", correct="D"))
        exporter.finalize()
        shot_dir = os.path.join(self.dir, bf.SHOT_SUBDIR)
        os.makedirs(shot_dir)
        for index in (1, 2, 3):
            path = os.path.join(shot_dir, f"{index:03d}_000000.png")
            with open(path, "wb"):
                pass                  # 内容无所谓，读图已被打桩
        self.answers = {1: "A", 2: None, 3: "B"}
        self.said = []

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def read_md(self):
        with open(os.path.join(self.dir, MD_NAME), encoding="utf-8") as f:
            return f.read()

    def run_backfill(self, **kwargs):
        def fake_recover(_recoverer, path):
            index = bf.shot_index(os.path.basename(path))
            return self.answers[index], 12

        with mock.patch.object(bf, "make_recoverer",
                               lambda: mock.Mock(logs=["重认日志"])), \
                mock.patch.object(bf, "recover_one", side_effect=fake_recover):
            return bf.backfill(self.dir, say=self.said.append, **kwargs)

    def test_fills_empty_and_keeps_existing(self):
        stats = self.run_backfill()
        self.assertEqual((stats["filled"], stats["kept"], stats["failed"]),
                         (1, 1, 1))
        text = self.read_md()
        self.assertIn("**正确答案：A**", text)          # 新填
        self.assertIn("**正确答案：D**", text)          # 原有保留
        self.assertIn(MISSING_CORRECT, text)            # 没取到仍留空
        self.assertEqual(text.count("# 题目与答案"), 1)  # 头部没重复
        self.assertEqual(text.count("## "), 3)
        self.assertTrue(any("重认日志" in line for line in self.said))
        if HAS_OPENPYXL:
            sheet = load_workbook(os.path.join(
                self.dir, "题目与答案.xlsx")).active
            self.assertEqual(sheet.cell(row=2, column=5).value, "甲")
            self.assertEqual(sheet.cell(row=2, column=6).value, "A")

    def test_force_overwrites_existing(self):
        stats = self.run_backfill(force=True)
        self.assertEqual((stats["filled"], stats["kept"]), (2, 0))
        text = self.read_md()
        self.assertNotIn("**正确答案：D**", text)
        self.assertEqual(text.count("**正确答案：B**"), 1)
        if HAS_OPENPYXL:
            sheet = load_workbook(os.path.join(
                self.dir, "题目与答案.xlsx")).active
            self.assertEqual(sheet.cell(row=4, column=6).value, "B")

    def test_dry_run_keeps_files(self):
        before = self.read_md()
        stats = self.run_backfill(dry_run=True)
        self.assertEqual(stats["filled"], 1)
        self.assertEqual(self.read_md(), before)
        self.assertTrue(any("dry-run" in line for line in self.said))

    def test_created_time_preserved(self):
        before = [line for line in self.read_md().splitlines()
                  if line.startswith("- 创建：")]
        self.run_backfill()
        after = [line for line in self.read_md().splitlines()
                 if line.startswith("- 创建：")]
        self.assertEqual(before, after)

    def test_rewrite_only_skips_ocr(self):
        before = self.read_md()
        with mock.patch.object(bf, "recover_one") as recover:
            stats = bf.backfill(self.dir, rewrite_only=True,
                                say=self.said.append)
        recover.assert_not_called()
        self.assertEqual(stats["total"], 3)
        self.assertEqual(self.read_md(), before)      # 内容不变，只重写
        self.assertTrue(any("答案保持原样" in line for line in self.said))

    def test_empty_batch_writes_nothing(self):
        empty = os.path.join(self.dir, "empty")
        os.makedirs(empty)
        with mock.patch.object(bf, "make_recoverer",
                               lambda: mock.Mock(logs=[])):
            stats = bf.backfill(empty, say=self.said.append)
        self.assertEqual(stats["total"], 0)
        self.assertFalse(os.path.exists(os.path.join(empty, MD_NAME)))


if __name__ == "__main__":
    unittest.main()
