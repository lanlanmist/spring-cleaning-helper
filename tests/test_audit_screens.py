# -*- coding: utf-8 -*-
"""tools/audit_screens.py 的检查项：只喂构造出来的回放结果，不碰 OCR。

每拍收口的“全存档审计”就靠这几个判据，判据改错会让整批回归失去意义，
所以逐条钉住。
"""

import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")


def load_audit():
    """按文件路径加载，避免把 tools 目录塞进 sys.path（会和 paddleocr 的 tools 抢名字）。"""
    spec = importlib.util.spec_from_file_location(
        "_test_audit_screens", os.path.join(TOOLS, "audit_screens.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load_audit()


def question_page(options, question="[多选题] 以下哪些说法正确？"):
    return {"state": "question", "question": question,
            "options": {k: {"text": t, "pos": [540, 726 + i * 165]}
                        for i, (k, t) in enumerate(sorted(options.items()))}}


class CleanPageTest(unittest.TestCase):
    def test_clean_question_page_silent(self):
        info = question_page({"A": "本行正式员工", "B": "外包人员",
                              "C": "退休返聘人员", "D": "本行实习生"})
        self.assertEqual([], audit.audit_page(info))

    def test_result_page_silent(self):
        self.assertEqual([], audit.audit_page(
            {"state": "result", "correct": "B"}))

    def test_group_end_needs_no_answer(self):
        """组结束页没有“正确答案：X”是正常的，不算毛病。"""
        self.assertEqual([], audit.audit_page({"state": "group_end"}))


class QuestionPageTest(unittest.TestCase):
    def test_empty_option(self):
        info = question_page({"A": "甲", "B": "乙", "C": "", "D": "丁"})
        self.assertEqual(["EMPTY C"], audit.audit_page(info))

    def test_no_options(self):
        info = {"state": "question", "question": "题干", "options": {}}
        self.assertEqual(["EMPTY *"], audit.audit_page(info))

    def test_letter_prefix_residue(self):
        info = question_page({"A": "A:df -h", "B": "du -sh /*",
                              "C": "ls -1 /", "D": "free -m"})
        self.assertEqual(["JUNK A"], audit.audit_page(info))

    def test_leading_dot_residue(self):
        info = question_page({"A": ".正确", "B": "错误"})
        self.assertEqual(["DOT A"], audit.audit_page(info))

    def test_ascii_dot_before_latin_kept(self):
        """.NET 框架 是正文，不该被 DOT 判据打中。"""
        info = question_page({"A": ".NET 框架", "B": "Java 虚拟机",
                              "C": "Python 解释器", "D": "Node.js"})
        self.assertEqual([], audit.audit_page(info))

    def test_letter_gap(self):
        info = question_page({"A": "甲", "B": "乙", "D": "丁"})
        self.assertEqual(["GAP ABD"], audit.audit_page(info))

    def test_question_tail_duplicate(self):
        info = question_page(
            {"A": "甲", "B": "乙", "C": "丙", "D": "存放临时文件"},
            question="[单选题] /tmp 目录的用途？ A:存放临时文件")
        self.assertEqual(["DUP D"], audit.audit_page(info))


class OtherStatesTest(unittest.TestCase):
    def test_result_without_answer(self):
        self.assertEqual(["NOCORRECT"], audit.audit_page(
            {"state": "result", "correct": None}))

    def test_unknown_state_reported_but_not_failing(self):
        info = {"state": "unknown"}
        self.assertEqual(["STATE unknown"], audit.audit_page(info))
        self.assertNotIn("state", audit.FAILING)


class CollectShotsTest(unittest.TestCase):
    """这几条读的是本机 `screenshots/` 里的真机批次（不进 git、不进快照）。

    素材不在时整类跳过——否则从仓里克隆出来跑 `unittest discover` 就是三条红，
    与代码对不对无关。
    """

    @classmethod
    def setUpClass(cls):
        for rel in ("screenshots/20261125_175902", "screenshots/20261125_174408"):
            if not audit._png_in(os.path.join(ROOT, rel)):
                raise unittest.SkipTest("本机缺真机批次：%s" % rel)

    def test_explicit_dir_found(self):
        shots = audit.collect_shots(["screenshots/20261125_175902"])
        self.assertTrue(shots)
        self.assertTrue(all(s.endswith(".png") for s in shots))

    def test_ai_window_shot_skipped(self):
        """ai###_*.png 是 AI 窗口取证图（PC 屏幕），不能当答题页审。"""
        shots = audit.collect_shots(["screenshots/20261125_174408"])
        self.assertTrue(shots)
        self.assertFalse([s for s in shots
                          if os.path.basename(s).startswith("ai")])

    def test_newest_batch_picked(self):
        """不填路径时取最近的批次（目录化的新批次 png 沉在“截图/”里）。"""
        root = os.path.join(ROOT, "screenshots")
        newest = sorted(d for d in os.listdir(root)
                        if os.path.isdir(os.path.join(root, d)))[-1]
        shots = audit.collect_shots([], last=1)
        self.assertTrue(shots)
        self.assertTrue(all(newest in s for s in shots))

    def test_missing_path_yields_nothing(self):
        self.assertEqual([], audit.collect_shots(["screenshots/不存在_000000"]))


if __name__ == "__main__":
    unittest.main()
