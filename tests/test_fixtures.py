# -*- coding: utf-8 -*-
"""夹具自检：防止录错的夹具把回归测试变成"假通过"。

新增夹具时若坐标越界、状态拼错、期望字母不在 A-H，这里会先拦下来。
"""

import unittest

from tests import lines_of, load_fixtures

STATES = ("question", "submitted", "result", "group_end", "unknown")
REQUIRED_KEYS = ("shot", "frame_w", "frame_h", "state", "ocr_lines",
                 "expect")


class FixtureIntegrityTest(unittest.TestCase):

    def test_required_keys(self):
        for fx in load_fixtures():
            for key in REQUIRED_KEYS:
                with self.subTest(fixture=fx["name"], key=key):
                    self.assertIn(key, fx)

    def test_state_is_known(self):
        for fx in load_fixtures():
            with self.subTest(fixture=fx["name"]):
                self.assertIn(fx["state"], STATES)

    def test_boxes_inside_frame(self):
        for fx in load_fixtures():
            for box, text in lines_of(fx):
                with self.subTest(fixture=fx["name"], text=text[:12]):
                    self.assertEqual(4, len(box))
                    xs = [p[0] for p in box]
                    ys = [p[1] for p in box]
                    self.assertGreaterEqual(min(xs), 0)
                    self.assertGreaterEqual(min(ys), 0)
                    self.assertLessEqual(max(xs), fx["frame_w"])
                    self.assertLessEqual(max(ys), fx["frame_h"])

    def test_letters_within_alphabet(self):
        for fx in load_fixtures():
            for letter in fx["expect"].get("letters", []):
                with self.subTest(fixture=fx["name"], letter=letter):
                    self.assertIn(letter, "ABCDEFGH")

    def test_question_fixtures_have_expectations(self):
        for fx in load_fixtures():
            if fx["state"] != "question":
                continue
            with self.subTest(fixture=fx["name"]):
                self.assertIn("letters", fx["expect"])
                self.assertIn("letters_direct", fx["expect"])
                self.assertTrue(fx["expect"]["qtype"])


if __name__ == "__main__":
    unittest.main()
