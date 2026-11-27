# -*- coding: utf-8 -*-
"""S6a：`core.answer.extract` —— AI 回复 → 答案字母。

两层测试：

- **语料回归**：`tests/data/ai_replies/cases.json` 里每条真实/构造回复跑一遍，
  通过率 ≥ 95%（文档要求），而 `expect: null` 的负例要求 100%——
  "不猜"是硬约束，随机点选会把正确率污染成噪声。
- **逐层规则**：L1 取最后一个、L2 取最后一行、L4 只在唯一提及时成立，
  以及全角/代码块/选项复述这些真机上真会遇到的干扰。

语料首批是按各站网页常见格式构造的（source 字段有标注）；S6b 真机跑完
之后由 tools 把 `logs/ai_replies/` 里的原文导出进来替换，同一份测试不用改。
"""

import json
import os
import unittest

from core.answer import extract_answer, is_judge, looks_multi, normalize

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "data", "ai_replies", "cases.json")

OPTIONS = {"A": "封装", "B": "继承", "C": "多态", "D": "重载"}
JUDGE = {"A": "正确", "B": "错误"}


def load_cases():
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)["cases"]


class CorpusTest(unittest.TestCase):
    """语料回归：这是 S6a 唯一能替代真机验收的客观指标。"""

    def test_pass_rate_at_least_95_percent(self):
        cases = load_cases()
        self.assertGreaterEqual(len(cases), 20, "语料太少，回归失去意义")
        wrong = []
        for case in cases:
            got = extract_answer(case["reply"], case["options"],
                                 multi=case.get("multi", False))
            if got != case["expect"]:
                wrong.append("%s: 期望 %r 实得 %r（%s）"
                             % (case["id"], case["expect"], got,
                                case.get("source", "")))
        rate = 1.0 - len(wrong) / float(len(cases))
        self.assertGreaterEqual(rate, 0.95, "\n" + "\n".join(wrong))

    def test_no_answer_cases_are_never_guessed(self):
        for case in load_cases():
            if case["expect"] is not None:
                continue
            got = extract_answer(case["reply"], case["options"],
                                 multi=case.get("multi", False))
            self.assertIsNone(got, "%s 不该判出答案，实得 %r"
                              % (case["id"], got))


class LayerTest(unittest.TestCase):

    def test_last_explicit_answer_wins(self):
        reply = "我最初认为是 A。\n\n但重新核对后，正确答案是：C"
        self.assertEqual("C", extract_answer(reply, OPTIONS))

    def test_answer_wei_is_accepted(self):
        self.assertEqual("D", extract_answer("最终答案为 D", OPTIONS))

    def test_last_bare_letter_line_wins(self):
        self.assertEqual("B", extract_answer("A\n\nB\n", OPTIONS))

    def test_heading_and_bold(self):
        self.assertEqual("A", extract_answer("### 答案：A", OPTIONS))
        self.assertEqual("C", extract_answer("**C**", OPTIONS))

    def test_letter_outside_options_is_rejected(self):
        """回了本题没有的字母：宁可不答，也不能点到不存在的选项。"""
        self.assertIsNone(extract_answer("答案：E", OPTIONS))

    def test_code_block_is_dropped(self):
        reply = ("先看代码：\n\n```python\nA = B + 1\n```\n\n所以答案是 D。")
        self.assertEqual("D", extract_answer(reply, OPTIONS))

    def test_option_echo_is_not_an_answer(self):
        reply = "选项 A. 封装、B. 继承、C. 多态 都属于面向对象的特征。"
        self.assertIsNone(extract_answer(reply, OPTIONS))

    def test_mention_needs_exactly_one_letter(self):
        self.assertEqual("B", extract_answer("选项 B 是继承", OPTIONS))
        self.assertIsNone(extract_answer("选项 A 和 B 都合理", OPTIONS))

    def test_single_takes_first_multi_keeps_all(self):
        self.assertEqual("B", extract_answer("答案：B、C", OPTIONS))
        self.assertEqual("BC", extract_answer("答案：C,B,B", OPTIONS,
                                              multi=True))

    def test_empty_reply(self):
        self.assertIsNone(extract_answer("", OPTIONS))
        self.assertIsNone(extract_answer("   \n  ", OPTIONS))


class JudgeTest(unittest.TestCase):

    def test_judge_detected_by_option_text(self):
        self.assertTrue(is_judge(JUDGE))
        self.assertTrue(is_judge({"A": "是", "B": "否"}))
        self.assertFalse(is_judge(OPTIONS))
        self.assertFalse(is_judge({"A": "正确", "B": "不完全正确",
                                   "C": "错误"}), "三个选项不当判断题")

    def test_negative_beats_positive(self):
        """'不正确' 里含 '正确'，顺序错了会答反。"""
        self.assertEqual("B", extract_answer("这个说法不正确。", JUDGE))
        self.assertEqual("B", extract_answer("该说法错误。", JUDGE))

    def test_positive(self):
        self.assertEqual("A", extract_answer("是的，符合定义。", JUDGE))

    def test_judge_falls_back_to_letter(self):
        self.assertEqual("B", extract_answer("答案：B", JUDGE))

    def test_judge_words_do_not_leak_into_choice_questions(self):
        self.assertIsNone(extract_answer("这道题的说法是正确的。", OPTIONS))


class OptionsShapeTest(unittest.TestCase):
    """线上传 `{letter: {"pos", "text"}}`，测试与工具里还有三种形状。"""

    def test_online_shape(self):
        options = {"A": {"pos": (1, 2), "text": "甲"},
                   "B": {"pos": (3, 4), "text": "乙"}}
        self.assertEqual("B", extract_answer("答案：B", options))

    def test_str_dict(self):
        self.assertEqual("B", extract_answer("答案：B", {"A": "甲", "B": "乙"}))

    def test_letter_sequence(self):
        self.assertEqual("B", extract_answer("答案：B", ["A", "B"]))
        self.assertEqual("B", extract_answer("答案：B", {"A", "B"}))

    def test_no_options(self):
        self.assertIsNone(extract_answer("答案：B", None))
        self.assertIsNone(extract_answer("答案：B", {}))


class NormalizeTest(unittest.TestCase):

    def test_fullwidth_and_zero_width(self):
        self.assertIn("答案:B", normalize("答案：Ｂ"))
        self.assertEqual("B", normalize("\u200bB"))

    def test_code_fence_dropped(self):
        self.assertNotIn("print", normalize("```python\nprint(A)\n```"))

    def test_inline_code_content_kept(self):
        self.assertEqual("B", normalize("`B`"))

    def test_marks_removed(self):
        self.assertEqual("C", normalize("### **C**"))

    def test_looks_multi(self):
        self.assertTrue(looks_multi("以下说法正确的有（多选）"))
        self.assertTrue(looks_multi("多项选择：以下哪些属于…"))
        self.assertFalse(looks_multi("单选题：以下说法正确的是"))


if __name__ == "__main__":
    unittest.main()
