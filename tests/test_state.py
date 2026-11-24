# -*- coding: utf-8 -*-
"""页面状态判定：夹具回归 + 新旧实现等价性。

等价性这一条是 S1 的安全网：把判定逻辑从 VisionMixin 搬到 core.state 时，
只要新旧两端对同一批 OCR 结果给出完全相同的 (state, 坐标)，就说明重构
没有改变任何行为。
"""

import types
import unittest

from core.state import box_center, detect_state, extract_correct_answer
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


class BoxCenterTest(unittest.TestCase):

    def test_center_of_square(self):
        box = [[0, 0], [10, 0], [10, 20], [0, 20]]
        self.assertEqual((5.0, 10.0), box_center(box))

    def test_equivalent_to_mixin(self):
        box = [[3.5, 7.0], [13.5, 7.0], [13.5, 27.0], [3.5, 27.0]]
        self.assertEqual(VisionMixin._box_center(box), box_center(box))


if __name__ == "__main__":
    unittest.main()
