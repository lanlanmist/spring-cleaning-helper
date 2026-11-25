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


if __name__ == "__main__":
    unittest.main()
