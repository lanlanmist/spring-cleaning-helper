# -*- coding: utf-8 -*-
"""题面残缺提醒：四个选项渲染成同一段文本时，日志里要留一句。"""

import unittest

from automation import AutomationMixin


class FakeAuto(AutomationMixin):
    def __init__(self):
        self.logs = []

    def log(self, msg):
        self.logs.append(msg)


def opts(*texts):
    return {chr(ord("A") + i): {"text": t, "pos": (540, 800 + i * 160)}
            for i, t in enumerate(texts)}


class DegenerateOptionsTest(unittest.TestCase):
    def test_all_same_warns(self):
        """q015：四个选项都只剩 `txt`。"""
        app = FakeAuto()
        app._note_option_texts(opts("txt", "txt", "‘txt", "txt"))
        self.assertTrue(any("选项文本全部相同" in m for m in app.logs),
                        app.logs)

    def test_distinct_silent(self):
        app = FakeAuto()
        app._note_option_texts(opts("tail", "head", "cat", "less"))
        self.assertEqual([], app.logs)

    def test_single_option_silent(self):
        """只剩一个选项（长题滚动中途）不算“全部相同”。"""
        app = FakeAuto()
        app._note_option_texts(opts("tail"))
        self.assertEqual([], app.logs)

    def test_empty_texts_ignored(self):
        app = FakeAuto()
        app._note_option_texts(opts("", ""))
        self.assertEqual([], app.logs)


class SameRowTest(unittest.TestCase):
    """坐标重合：真机 1125 第四轮 Q1，A/B 同在 y=752、C/D 同在 y=1450。"""

    def test_overlapping_rows_warn(self):
        app = FakeAuto()
        app._note_option_rows({
            "A": {"text": "x", "pos": (540, 753)},
            "B": {"text": "y", "pos": (540, 752)},
            "C": {"text": "z", "pos": (540, 1450)},
            "D": {"text": "w", "pos": (540, 1451)}})
        self.assertEqual(2, sum("几乎重合" in m for m in app.logs), app.logs)

    def test_distinct_rows_silent(self):
        app = FakeAuto()
        app._note_option_rows({
            "A": {"text": "x", "pos": (540, 753)},
            "B": {"text": "y", "pos": (540, 984)},
            "C": {"text": "z", "pos": (540, 1217)},
            "D": {"text": "w", "pos": (540, 1451)}})
        self.assertEqual([], app.logs)

    def test_second_tap_on_same_row_skipped(self):
        app = FakeAuto()
        tapped = {"A": (540, 753)}
        self.assertTrue(app._same_row_tapped("B", (540, 752), tapped))
        self.assertIn("跳过以免反选", app.logs[0])

    def test_far_row_not_skipped(self):
        app = FakeAuto()
        self.assertFalse(app._same_row_tapped("B", (540, 984),
                                             {"A": (540, 753)}))
        self.assertEqual([], app.logs)


if __name__ == "__main__":
    unittest.main()
