# -*- coding: utf-8 -*-
"""bench_ocr 的纯函数：逐行 diff、档位展开、汇总口径。

真跑引擎的路径留给 `python tools/bench_ocr.py`（两张图就要好几秒），这里只测
「怎么比、怎么算」——这部分出错会让 A/B 结论整体失真，而真跑时看不出来。
"""

import importlib.util
import os
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "tools")


def _load_bench():
    """按文件路径加载，避免把 tools 目录塞进 sys.path（会和第三方包自带的同名子包抢名字）。"""
    spec = importlib.util.spec_from_file_location(
        "_test_bench_ocr", os.path.join(TOOLS, "bench_ocr.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = _load_bench()


def row(**kwargs):
    """一条最少字段的结果行；需要什么覆盖什么。"""
    base = {"lines": 0, "full_ms": 0, "parse_ms": 0, "q_ratio": 1.0,
            "letters_ok": True, "partial": False}
    base.update(kwargs)
    return base


class LineTextsTest(unittest.TestCase):
    def test_strips_and_drops_boxes(self):
        lines = [([[0, 0], [1, 0], [1, 1], [0, 1]], "  A. 选项 "), (None, None)]
        self.assertEqual(bench.line_texts(lines), ["A. 选项", ""])

    def test_empty(self):
        self.assertEqual(bench.line_texts(None), [])
        self.assertEqual(bench.line_texts([]), [])


class DiffLinesTest(unittest.TestCase):
    def test_identical_is_quiet(self):
        lines = ["题干", "A. 甲", "B. 乙"]
        self.assertEqual(bench.diff_lines(lines, list(lines)), ([], []))

    def test_missing_line_shows_on_the_side_that_has_it(self):
        # 左边多一行、右边没有 → 这行算“左边独有”
        only_left, only_right = bench.diff_lines(["题干", "A. 甲"], ["题干"])
        self.assertEqual(only_left, ["A. 甲"])
        self.assertEqual(only_right, [])

    def test_changed_line_shows_on_both_sides(self):
        only_left, only_right = bench.diff_lines(["单选题 3/5"], ["单选题3/5"])
        self.assertEqual(only_left, ["单选题 3/5"])
        self.assertEqual(only_right, ["单选题3/5"])

    def test_duplicates_are_counted_not_collapsed(self):
        # 页面里两行一样的文字、少认出一行时，用集合比对会当成没差异
        only_left, only_right = bench.diff_lines(["A", "A"], ["A"])
        self.assertEqual(len(only_left) + len(only_right), 1)

    def test_order_changes_show_up(self):
        only_left, only_right = bench.diff_lines(["甲", "乙"], ["乙", "甲"])
        self.assertTrue(only_left and only_right)


class PlanTest(unittest.TestCase):
    def test_default_and_multi_engines(self):
        self.assertEqual(bench.plan("rapid", ""), [("rapid", "rapid", {})])
        self.assertEqual(bench.plan("rapid,rapid", ""),
                         [("rapid", "rapid", {}), ("rapid", "rapid", {})])

    def test_limits_become_rapid_labels(self):
        self.assertEqual(bench.plan("rapid", "640, 576"),
                         [("rapid", "rapid", {}),
                          ("rapid@640", "rapid", {"limit_side_len": 640}),
                          ("rapid@576", "rapid", {"limit_side_len": 576})])

    def test_blank_and_padded_entries_ignored(self):
        self.assertEqual(bench.plan(" rapid , ", " , "), [("rapid", "rapid", {})])


class SummarizeTest(unittest.TestCase):
    def test_partial_kept_out_of_the_denominator(self):
        rows = [row(letters_ok=True, parse_ms=100),
                row(letters_ok=False, parse_ms=300),
                row(letters_ok=False, partial=True, parse_ms=900)]
        summary = bench.summarize(rows)
        self.assertEqual((summary["hit"], summary["scored"]), (1, 2))
        self.assertAlmostEqual(summary["rate"], 0.5)
        self.assertAlmostEqual(summary["mean_ms"], 200)   # partial 不计耗时
        self.assertAlmostEqual(summary["avg_lines"], 0)

    def test_all_partial_does_not_divide_by_zero(self):
        summary = bench.summarize([row(partial=True, parse_ms=500)])
        self.assertEqual(summary["scored"], 0)
        self.assertEqual(summary["rate"], 0.0)
        self.assertEqual(summary["mean_ms"], 0.0)

    def test_empty_rows(self):
        summary = bench.summarize([])
        self.assertEqual((summary["hit"], summary["avg_lines"]), (0, 0))

    def test_median_for_even_count(self):
        self.assertAlmostEqual(
            bench.summarize([row(parse_ms=100), row(parse_ms=300)])["median_ms"],
            200)


class CallTimerTest(unittest.TestCase):
    def test_first_call_is_full_screen_total_is_sum(self):
        timer = bench.CallTimer(lambda frame: [frame])
        timer("整帧")
        timer("竖带")
        self.assertEqual(timer.calls[0] >= 0, True)
        self.assertAlmostEqual(timer.total_ms, sum(timer.calls))
        self.assertAlmostEqual(timer.full_ms, timer.calls[0])

    def test_no_calls_reads_as_zero(self):
        timer = bench.CallTimer(lambda frame: [])
        self.assertEqual((timer.full_ms, timer.total_ms), (0.0, 0))


if __name__ == "__main__":
    unittest.main()
