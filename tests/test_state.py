# -*- coding: utf-8 -*-
"""页面状态判定：夹具回归 + 新旧实现等价性。

等价性这一条是 S1 的安全网：把判定逻辑从 VisionMixin 搬到 core.state 时，
只要新旧两端对同一批 OCR 结果给出完全相同的 (state, 坐标)，就说明重构
没有改变任何行为。
"""

import types
import unittest

from core.state import (answer_label_band, box_center, detect_state,
                       extract_correct_answer)
from tests import lines_of, load_fixtures
from vision import VisionMixin

KNOWN_STATES = ("question", "submitted", "result", "group_end", "unknown")


class DetectStateTest(unittest.TestCase):

    def test_fixture_states(self):
        """真实页面夹具的判态结果必须与录制时一致。"""
        fixtures = load_fixtures()
        self.assertGreaterEqual(len(fixtures), 6)
        for fx in fixtures:
            with self.subTest(fixture=fx["name"]):
                state, _pos = detect_state(lines_of(fx), fx["frame_h"])
                self.assertEqual(fx["state"], state)

    def test_state_and_click_pos_equivalent_to_mixin(self):
        """委托前后结果逐字段相等（含“确定/下一题”按钮坐标）。"""
        stub = types.SimpleNamespace(_box_center=VisionMixin._box_center)
        for fx in load_fixtures():
            lines = lines_of(fx)
            with self.subTest(fixture=fx["name"]):
                self.assertEqual(
                    detect_state(lines, fx["frame_h"]),
                    VisionMixin._detect_state(stub, lines, fx["frame_h"]))

    def test_all_states_covered(self):
        """夹具集合必须覆盖全部状态，否则这条回归是残缺的。"""
        covered = {fx["state"] for fx in load_fixtures()}
        self.assertEqual(set(KNOWN_STATES), covered)

    def test_empty_lines_is_unknown(self):
        self.assertEqual(detect_state([], 2400)[0], "unknown")


class CorrectAnswerTest(unittest.TestCase):

    def test_fixture_correct_answers(self):
        """判分页夹具的“正确答案”提取结果必须与录制时一致。"""
        for fx in load_fixtures():
            if fx["state"] not in ("result", "group_end"):
                continue
            with self.subTest(fixture=fx["name"]):
                self.assertEqual(fx["expect"].get("correct"),
                                 extract_correct_answer(lines_of(fx)))

    def test_equivalent_to_mixin(self):
        for fx in load_fixtures():
            lines = lines_of(fx)
            with self.subTest(fixture=fx["name"]):
                self.assertEqual(extract_correct_answer(lines),
                                 VisionMixin._extract_correct_answer(lines))

    def test_multi_answer_joined_by_comma(self):
        fx = next(f for f in load_fixtures() if f["name"] == "r_multi")
        self.assertEqual("A,D", extract_correct_answer(lines_of(fx)))


class CorrectAnswerSplitBoxTest(unittest.TestCase):
    """「正确答案：」与字母被切成两个检测框时的取回。

    坐标取自实机判分页（1080x2310）：标签 x 80–301 / y 1285–1328，
    字母 x 340–369 / y 1290–1323。改之前这种页面永远取不到答案。
    """

    @staticmethod
    def box(x0, y0, x1, y1):
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]

    def test_letter_in_same_row_right(self):
        lines = [(self.box(80, 1285, 301, 1328), "正确答案："),
                 (self.box(340, 1290, 369, 1323), "B")]
        self.assertEqual("B", extract_correct_answer(lines))

    def test_multi_letters_in_same_row(self):
        lines = [(self.box(80, 1285, 301, 1328), "正确答案："),
                 (self.box(340, 1290, 520, 1323), "A、C")]
        self.assertEqual("A,C", extract_correct_answer(lines))

    def test_letter_on_next_line(self):
        """答案另起一行、与标签左对齐的排版。"""
        lines = [(self.box(80, 1285, 301, 1328), "正确答案："),
                 (self.box(80, 1345, 110, 1385), "A")]
        self.assertEqual("A", extract_correct_answer(lines))

    def test_option_line_is_not_answer(self):
        """右侧同行框是选项行 “B:错误” 时不能当答案。"""
        lines = [(self.box(80, 1285, 301, 1328), "正确答案："),
                 (self.box(340, 1290, 500, 1323), "B:错误")]
        self.assertIsNone(extract_correct_answer(lines))

    def test_single_box_still_wins(self):
        """同一框内已有字母时走原路径，不被相邻框干扰。"""
        lines = [(self.box(80, 1285, 400, 1328), "正确答案：A,C"),
                 (self.box(450, 1290, 480, 1323), "B")]
        self.assertEqual("A,C", extract_correct_answer(lines))

    def test_letter_far_below_ignored(self):
        """远离标签（超过一行行距）的纯字母框不参与。"""
        lines = [(self.box(80, 1285, 301, 1328), "正确答案："),
                 (self.box(80, 1700, 110, 1740), "A")]
        self.assertIsNone(extract_correct_answer(lines))


class AnswerLabelBandTest(unittest.TestCase):
    """标签行放大重认的裁剪区域：只包围标签行及其右侧空白。"""

    BOX = [[80, 1285], [301, 1285], [301, 1328], [80, 1328]]

    def test_band_wraps_label_row(self):
        band = answer_label_band([(self.BOX, "正确答案：")], 1080)
        # 行高 43：左侧留 1 行、上留半行、右侧留 6 行、下留 1.6 行
        self.assertAlmostEqual(80 - 43, band[0])
        self.assertAlmostEqual(1285 - 21.5, band[1])
        self.assertAlmostEqual(301 + 6 * 43, band[2])
        self.assertAlmostEqual(1328 + 1.6 * 43, band[3])

    def test_no_label_returns_none(self):
        self.assertIsNone(answer_label_band([(self.BOX, "得分：5 分")], 1080))

    def test_clamped_to_frame(self):
        edge = [[900, 100], [1060, 100], [1060, 150], [900, 150]]
        self.assertEqual(1080, answer_label_band([(edge, "正确答案：")], 1080)[2])
        left = [[5, 100], [120, 100], [120, 150], [5, 150]]
        self.assertEqual(0, answer_label_band([(left, "正确答案：")], 1080)[0])


class BoxCenterTest(unittest.TestCase):

    def test_center_of_square(self):
        box = [[0, 0], [10, 0], [10, 20], [0, 20]]
        self.assertEqual((5.0, 10.0), box_center(box))

    def test_equivalent_to_mixin(self):
        box = [[3.5, 7.0], [13.5, 7.0], [13.5, 27.0], [3.5, 27.0]]
        self.assertEqual(VisionMixin._box_center(box), box_center(box))


if __name__ == "__main__":
    unittest.main()
