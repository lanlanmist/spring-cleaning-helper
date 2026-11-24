# -*- coding: utf-8 -*-
"""题目页解析回归：用录好的 OCR 结果断言题干与选项。

只测"解析"这一段，不跑 OCR；因此 S3 换引擎时如果只是识别质量变化，
这些断言会立刻告诉你变化影响了哪一题。
"""

import unittest

from quiz_parser import TYPE_WORDS, parse_question_page
from tests import lines_of, load_fixtures


def question_fixtures():
    return [fx for fx in load_fixtures() if fx["state"] == "question"]


class QuestionParseTest(unittest.TestCase):

    def test_direct_parse_matches_fixture(self):
        """全屏 OCR 直读的选项字母集合必须与录制时一致。"""
        self.assertGreaterEqual(len(question_fixtures()), 3)
        for fx in question_fixtures():
            with self.subTest(fixture=fx["name"]):
                _, opts = parse_question_page(lines_of(fx), fx["frame_w"],
                                              fx["frame_h"])
                self.assertEqual(fx["expect"]["letters_direct"], sorted(opts))

    def test_question_text_and_type(self):
        """题干非空，且带 [题型] 前缀。"""
        for fx in question_fixtures():
            with self.subTest(fixture=fx["name"]):
                question, _ = parse_question_page(lines_of(fx), fx["frame_w"],
                                                 fx["frame_h"])
                self.assertTrue(question)
                self.assertTrue(any(w in question for w in TYPE_WORDS),
                                f"题干缺题型标签：{question!r}")
                qtype = question.split("]")[0].lstrip("[")
                self.assertEqual(fx["expect"]["qtype"], qtype)

    def test_band_fill_never_loses_options(self):
        """竖带补槽位只应补出选项，不应把已识别的选项弄丢。"""
        for fx in question_fixtures():
            with self.subTest(fixture=fx["name"]):
                expect = fx["expect"]
                self.assertLessEqual(set(expect["letters_direct"]),
                                     set(expect["letters"]))

    def test_click_positions_inside_frame(self):
        """选项点击坐标必须落在画面内，且横向取屏幕中线。"""
        for fx in question_fixtures():
            _, opts = parse_question_page(lines_of(fx), fx["frame_w"],
                                          fx["frame_h"])
            for letter, item in opts.items():
                with self.subTest(fixture=fx["name"], letter=letter):
                    x, y = item["pos"]
                    self.assertAlmostEqual(fx["frame_w"] / 2, x)
                    self.assertTrue(0 <= y <= fx["frame_h"])

    def test_option_text_not_empty(self):
        for fx in question_fixtures():
            _, opts = parse_question_page(lines_of(fx), fx["frame_w"],
                                          fx["frame_h"])
            for letter, item in opts.items():
                with self.subTest(fixture=fx["name"], letter=letter):
                    self.assertTrue(item["text"].strip())


if __name__ == "__main__":
    unittest.main()
