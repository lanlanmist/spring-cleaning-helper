# -*- coding: utf-8 -*-
"""刷题科目清单 `core/subjects.py`（S11）。

用户写一行字决定这一轮刷哪些科目：

    [重点业务][科技法规][研发陪练](LINUX|JAVA|SQL)

- 方括号里是顶级科目卡；
- 紧跟的圆括号是该大类里**只要刷**的几个子科目（大类里不是门门都要刷够）；
- 空串 = 不筛选（退回“已练习最少”的老规则）。

写法宽容是刻意的：手机输入法容易出全角括号、顿号，用户也常忘了方括号。
"""

import unittest

from core import subjects


class ParseTest(unittest.TestCase):
    def test_default_text_is_the_users_example(self):
        self.assertEqual(subjects.DEFAULT_TEXT,
                         "[重点业务][科技法规][研发陪练](LINUX|JAVA|SQL)")

    def test_default_list(self):
        rules = subjects.parse(subjects.DEFAULT_TEXT)
        self.assertEqual([rule.name for rule in rules],
                         ["重点业务", "科技法规", "研发陪练"])
        self.assertEqual(rules[0].children, ())
        self.assertEqual(rules[2].children, ("LINUX", "JAVA", "SQL"))

    def test_brackets_are_optional(self):
        rules = subjects.parse("重点业务、研发陪练(LINUX|JAVA)")
        self.assertEqual([rule.name for rule in rules],
                         ["重点业务", "研发陪练"])
        self.assertEqual(rules[1].children, ("LINUX", "JAVA"))

    def test_full_width_and_mixed_separators(self):
        """全角方括号/圆括号/竖线、顿号、斜杠、逗号都当分隔符。"""
        rules = subjects.parse("［重点业务］［研发陪练］（LINUX｜JAVA、SQL）")
        self.assertEqual([rule.name for rule in rules],
                         ["重点业务", "研发陪练"])
        self.assertEqual(rules[1].children, ("LINUX", "JAVA", "SQL"))

    def test_empty_text_means_no_filter(self):
        for raw in ("", "   ", None, 42, []):
            self.assertEqual([], subjects.parse(raw), repr(raw))

    def test_duplicates_are_dropped_in_order(self):
        rules = subjects.parse("[科技法规][科技法规][重点业务]")
        self.assertEqual([rule.name for rule in rules],
                         ["科技法规", "重点业务"])

    def test_unknown_text_is_one_rule_that_matches_nothing(self):
        """认不出的字不进任何卡片：挑卡时自然全落空（名单念出来也知道写错了）。"""
        rules = subjects.parse("???")
        self.assertEqual(len(rules), 1)
        self.assertFalse(rules[0].matches("科技法规"))

    def test_summary_is_readable(self):
        self.assertEqual(
            subjects.summary(subjects.parse(subjects.DEFAULT_TEXT)),
            "[重点业务]、[科技法规]、[研发陪练](LINUX|JAVA|SQL)")
        self.assertEqual("", subjects.summary([]))


class MatchTest(unittest.TestCase):
    def setUp(self):
        self.rules = subjects.parse(subjects.DEFAULT_TEXT)
        self.light, self.rules_card, self.dev = self.rules

    def test_top_level_card_matches_by_title(self):
        self.assertTrue(self.light.matches("重点业务"))
        self.assertFalse(self.light.matches("科技法规"))
        self.assertTrue(self.rules_card.matches("科技法规", ""))

    def test_children_are_recognized_by_name(self):
        self.assertTrue(self.dev.matches("LINUX", "研发陪练"))
        self.assertTrue(self.dev.matches("LINUX", ""),
                        "列表滚过大类标题后只剩子科目名，也得认")
        self.assertFalse(self.dev.matches("PYTHON", "研发陪练"),
                         "PYTHON 不在清单里")
        self.assertTrue(self.dev.matches("LINUX", "另一个大类"),
                        "大类名只做日志与去重键（OCR 会把它切碎），"
                        "科目身份以子科目名为准")

    def test_group_without_children_takes_all_of_them(self):
        rule = subjects.parse("[研发陪练]")[0]
        self.assertTrue(rule.matches("LINUX", "研发陪练"))
        self.assertTrue(rule.matches("PYTHON", "研发陪练"))
        self.assertTrue(rule.matches("研发陪练"), "大类自己也是一张卡")

    def test_spacing_and_case_do_not_matter(self):
        self.assertTrue(self.dev.matches(" linux ", "研发 陪练"))
        self.assertTrue(self.rules_card.matches("科 技 法 规"))

    def test_equality_reads_the_same_rule_as_equal(self):
        a = subjects.parse("[研发陪练](LINUX|JAVA)")[0]
        self.assertEqual(a, subjects.parse("研发陪练(LINUX|JAVA)")[0])
        self.assertNotEqual(a, subjects.parse("研发陪练(JAVA|LINUX)")[0],
                            "子项顺序不同就是另一条规则")


class EssayParseTest(unittest.TestCase):
    """S22：简答题清单与选择题同一套写法，只多一个 `essay` 标记。"""

    def test_default_essay_text_is_risk_transmission(self):
        self.assertEqual(subjects.DEFAULT_ESSAY_TEXT, "[风险传导]")

    def test_essay_flag_is_set_by_parse(self):
        rules = subjects.parse(subjects.DEFAULT_ESSAY_TEXT, essay=True)
        self.assertEqual([rule.name for rule in rules], ["风险传导"])
        self.assertTrue(rules[0].essay)
        self.assertFalse(subjects.parse("[风险传导]")[0].essay,
                         "默认（选择题）解析不带简答标记")

    def test_essay_flag_is_part_of_identity(self):
        """同一串字，选择题规则与简答题规则不是同一条。"""
        self.assertNotEqual(subjects.parse("[风险传导]", essay=True)[0],
                            subjects.parse("[风险传导]")[0])
        self.assertEqual(len({subjects.parse("[风险传导]", essay=True)[0],
                              subjects.parse("[风险传导]")[0]}), 2)

    def test_essay_rule_matches_the_same_way(self):
        rule = subjects.parse("[风险传导]", essay=True)[0]
        self.assertTrue(rule.matches("风险传导"))
        self.assertFalse(rule.matches("重点业务"))


if __name__ == "__main__":
    unittest.main()
