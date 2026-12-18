# -*- coding: utf-8 -*-
"""判分导出：目录里两个文件的内容、原子写入与占用降级。

全部在临时目录里跑，不碰 screenshots/；xlsx 用 openpyxl 读回校验。
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from core.exporter import (CONTENT_SEPARATOR, HEADERS, MD_NAME,
                           MISSING_CORRECT, MISSING_OPTION, XLSX_BUSY_NAME,
                           XLSX_NAME, SessionExporter, answer_content,
                           split_question)

HAS_OPENPYXL = True
try:
    from openpyxl import load_workbook
except ImportError:      # 环境缺 openpyxl 时跳过表结构断言，md 断言照跑
    HAS_OPENPYXL = False


def record(index=None, question="关于 Java 的说法正确的是？",
           options=None, correct="A,C", qtype="多选题"):
    item = {
        "time": "16:48:21",
        "qtype": qtype,
        "question": question,
        "options": {"A": "编译型语言", "B": "纯解释执行", "C": "用 JVM 运行"}
        if options is None else options,
        "correct": correct,
    }
    if index is not None:
        item["index"] = index
    return item


class SplitQuestionTest(unittest.TestCase):
    def test_square_bracket_label(self):
        self.assertEqual(split_question("[多选题] 关于 Java"),
                         ("多选题", "关于 Java"))

    def test_lenticular_bracket_label(self):
        self.assertEqual(split_question("【判断题】1+1=2"), ("判断题", "1+1=2"))

    def test_no_label_kept_whole(self):
        self.assertEqual(split_question("Java 是编译型语言"),
                         ("", "Java 是编译型语言"))

    def test_number_bracket_is_not_question_type(self):
        self.assertEqual(split_question("[1] 下列哪个正确"),
                         ("", "[1] 下列哪个正确"))

    def test_label_only(self):
        self.assertEqual(split_question("[单选题]"), ("单选题", ""))


class AnswerContentTest(unittest.TestCase):
    OPTIONS = {"A": "编译型语言", "B": "纯解释执行", "C": "用 JVM 运行"}

    def content(self, correct, options=None):
        return answer_content({"correct": correct,
                               "options": self.OPTIONS if options is None
                               else options})

    def test_single_answer(self):
        self.assertEqual(self.content("B"), "纯解释执行")

    def test_multiple_answers_in_letter_order(self):
        self.assertEqual(self.content("A,C"),
                         f"编译型语言{CONTENT_SEPARATOR}用 JVM 运行")

    def test_letters_normalized(self):
        # 小写与分隔符不影响取字母；顺序跟「正确答案」列一致（不做重排）
        self.assertEqual(self.content(" c 、 a "),
                         f"用 JVM 运行{CONTENT_SEPARATOR}编译型语言")

    def test_empty_answer_gives_empty_content(self):
        self.assertEqual(self.content(""), "")

    def test_unknown_letter_marked(self):
        self.assertEqual(self.content("D"), MISSING_OPTION)

    def test_blank_option_text_marked(self):
        self.assertEqual(self.content("B", {"B": "  "}), MISSING_OPTION)


class SessionExporterTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="export_test_")
        self.warns = []

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def export(self):
        return SessionExporter(self.dir, on_warn=self.warns.append)

    def read_md(self):
        with open(os.path.join(self.dir, MD_NAME), encoding="utf-8") as f:
            return f.read()

    def load_xlsx(self, name=XLSX_NAME):
        return load_workbook(os.path.join(self.dir, name))

    def test_first_add_creates_both_files(self):
        exporter = self.export()
        self.assertEqual(exporter.add(record()), 1)
        self.assertTrue(os.path.isfile(exporter.md_path))
        self.assertTrue(os.path.isfile(exporter.xlsx_path))

    def test_index_and_time_filled_automatically(self):
        exporter = self.export()
        exporter.add({"question": "第一题", "correct": "A"})
        exporter.add({"question": "第二题", "correct": "B"})
        self.assertEqual([r["index"] for r in exporter.records], [1, 2])
        self.assertTrue(all(r["time"] for r in exporter.records))

    @unittest.skipUnless(HAS_OPENPYXL, "未安装 openpyxl")
    def test_xlsx_header_and_rows(self):
        exporter = self.export()
        for n in range(3):
            exporter.add(record(question=f"第 {n + 1} 题"))
        sheet = self.load_xlsx().active
        self.assertEqual(tuple(c.value for c in sheet[1]), HEADERS)
        self.assertEqual(len(HEADERS), 6)
        self.assertEqual(sheet.max_row, 4)
        self.assertEqual([sheet.cell(row=r, column=1).value for r in (2, 3, 4)],
                         [1, 2, 3])
        self.assertEqual(sheet.cell(row=2, column=5).value,
                         f"编译型语言{CONTENT_SEPARATOR}用 JVM 运行")
        self.assertEqual(sheet.cell(row=2, column=6).value, "A,C")

    def test_essay_record_writes_our_own_answer(self):
        """S22：简答题不给官方答案，md 里写的是我方作答的那段话。"""
        exporter = self.export()
        exporter.add({"qtype": "简答题", "question": "请说明风险传导的路径",
                      "options": {}, "correct": "",
                      "answer": "风险逐级传导，最终落到客户。"})
        exporter.finalize()
        text = self.read_md()
        self.assertIn("**作答：风险逐级传导，最终落到客户。**", text)
        self.assertNotIn(MISSING_CORRECT, text)

    @unittest.skipUnless(HAS_OPENPYXL, "未安装 openpyxl")
    def test_essay_record_xlsx_content_is_the_answer(self):
        exporter = self.export()
        exporter.add({"qtype": "简答题", "question": "请说明风险传导的路径",
                      "options": {}, "correct": "", "answer": "风险逐级传导。"})
        sheet = self.load_xlsx().active
        self.assertEqual("风险逐级传导。", sheet.cell(row=2, column=5).value)
        self.assertEqual("简答题", sheet.cell(row=2, column=3).value)
        self.assertIn(sheet.cell(row=2, column=6).value, (None, ""))

    def test_md_appends_in_order(self):
        exporter = self.export()
        exporter.add(record(question="第一题"))
        exporter.add(record(question="第二题"))
        exporter.finalize()
        text = self.read_md()
        self.assertEqual(text.count("# 题目与答案"), 1)      # 头部只写一次
        self.assertLess(text.index("第一题"), text.index("第二题"))
        self.assertEqual(text.count("## "), 2)

    def test_missing_correct_left_blank(self):
        exporter = self.export()
        exporter.add(record(correct=""))
        self.assertIn(MISSING_CORRECT, self.read_md())
        if HAS_OPENPYXL:
            sheet = self.load_xlsx().active
            self.assertIn(sheet.cell(row=2, column=6).value, (None, ""))
            self.assertIn(sheet.cell(row=2, column=5).value, (None, ""))

    def test_options_go_to_md_only(self):
        exporter = self.export()
        exporter.add(record(options={"A": "选项甲", "B": "选项乙"}))
        text = self.read_md()
        self.assertIn("- A. 选项甲", text)
        self.assertIn("- B. 选项乙", text)
        if HAS_OPENPYXL:
            self.assertEqual(self.load_xlsx().active.max_column, len(HEADERS))

    def test_empty_exporter_writes_nothing(self):
        exporter = self.export()
        self.assertEqual(exporter.finalize(), 0)
        self.assertFalse(os.path.exists(os.path.join(self.dir, MD_NAME)))
        self.assertFalse(os.path.exists(os.path.join(self.dir, XLSX_NAME)))

    def test_rewrite_regenerates_both_files(self):
        exporter = self.export()
        exporter.add(record(question="旧题"))
        self.assertEqual(
            exporter.rewrite([record(question="第一题"),
                              record(question="第二题")],
                             created="2026-11-24 14:14:27"), 2)
        text = self.read_md()
        self.assertNotIn("旧题", text)                 # 整体重写而非追加
        self.assertEqual(text.count("# 题目与答案"), 1)
        self.assertEqual(text.count("## "), 2)
        self.assertIn("- 创建：2026-11-24 14:14:27", text)
        if HAS_OPENPYXL:
            sheet = self.load_xlsx().active
            self.assertEqual(sheet.max_row, 3)
            self.assertEqual(sheet.cell(row=3, column=4).value, "第二题")

    def test_rewrite_empty_writes_nothing(self):
        exporter = self.export()
        self.assertEqual(exporter.rewrite([]), 0)
        self.assertFalse(os.path.exists(exporter.md_path))
        self.assertFalse(os.path.exists(exporter.xlsx_path))

    @unittest.skipUnless(HAS_OPENPYXL, "未安装 openpyxl")
    def test_long_question_truncated(self):
        exporter = self.export()
        exporter.add(record(question="题" * 40000))
        cell = self.load_xlsx().active.cell(row=2, column=4).value
        self.assertLessEqual(len(cell), 32000 + 10)
        self.assertTrue(cell.endswith("（已截断）"))

    @unittest.skipUnless(HAS_OPENPYXL, "未安装 openpyxl")
    def test_busy_target_falls_back_to_alternate_name(self):
        exporter = self.export()
        real_replace = os.replace

        def flaky(src, dst, *args, **kwargs):
            if os.path.basename(dst) == XLSX_NAME:
                raise PermissionError(13, "被 Excel 占用")
            return real_replace(src, dst, *args, **kwargs)

        with mock.patch("core.exporter.os.replace", side_effect=flaky):
            exporter.add(record(question="占用时写入的题"))
        self.assertTrue(os.path.isfile(os.path.join(self.dir, XLSX_BUSY_NAME)))
        self.assertTrue(any("占用" in w or "写入失败" in w for w in self.warns))
        sheet = self.load_xlsx(XLSX_BUSY_NAME).active
        self.assertEqual(sheet.cell(row=2, column=4).value, "占用时写入的题")
        # 降级后不再逐题去撞主文件：后续题继续写备用名
        exporter.add(record(question="第二题"))
        self.assertEqual(self.load_xlsx(XLSX_BUSY_NAME).active.max_row, 3)

    def test_special_characters_kept(self):
        exporter = self.export()
        exporter.add(record(question="第一行\n第二行 | 竖线\t制表"))
        self.assertIn("第二行 | 竖线", self.read_md())
        if HAS_OPENPYXL:
            cell = self.load_xlsx().active.cell(row=2, column=4).value
            self.assertIn("\n", cell)


if __name__ == "__main__":
    unittest.main()
