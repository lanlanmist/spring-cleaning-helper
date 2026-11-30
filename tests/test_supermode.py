# -*- coding: utf-8 -*-
"""超能模式的纯函数层（core/supermode.py）。

夹具是**手写的 OCR 行**，形状与真实引擎一致：`(四点框, 文本)`，框是
左上/右上/右下/左下。手写而不是截图，是因为这里测的是"规则"——真实坐标
在真机验收里量，规则错了不该等真机才发现。
"""

import unittest

import numpy as np

from core import supermode as sm


def box(x0, y0, x1, y1):
    """四点框：左上 → 右上 → 右下 → 左下。"""
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


class NormalizeTest(unittest.TestCase):
    def test_full_width_and_spaces_fold_together(self):
        self.assertEqual(sm.normalize("　我的 任务（3）"), "我的任务(3)")
        self.assertEqual(sm.normalize("ＡＢＣ"), "abc")

    def test_fold_keeps_spaces_for_progress_regex(self):
        self.assertEqual(sm.fold("3 / 10"), "3 / 10")
        self.assertEqual(sm.normalize("3 / 10"), "3/10")


class FindTextTest(unittest.TestCase):
    def test_exact_beats_partial(self):
        lines = [
            (box(40, 900, 500, 950), "我的任务列表"),
            (box(40, 300, 400, 350), "我的任务"),
        ]
        pos, text = sm.find_text(lines, "我的任务")
        self.assertEqual(text, "我的任务")
        self.assertAlmostEqual(pos[0], 220.0)      # (40+400)/2
        self.assertAlmostEqual(pos[1], 325.0)      # (300+350)/2

    def test_full_width_and_space_differences_still_match(self):
        lines = [(box(10, 10, 110, 60), "学习 强行")]
        hit = sm.find_text(lines, "学习强行")
        self.assertIsNotNone(hit)

    def test_partial_hit_when_nothing_starts_with_it(self):
        lines = [(box(10, 400, 300, 450), "进入信息技术部页面")]
        hit = sm.find_text(lines, "信息技术部")
        self.assertEqual(hit[1], "进入信息技术部页面")

    def test_same_word_takes_the_upper_one(self):
        lines = [
            (box(10, 800, 200, 850), "我的任务"),
            (box(10, 200, 200, 250), "我的任务"),
        ]
        pos, _text = sm.find_text(lines, "我的任务")
        self.assertAlmostEqual(pos[1], 225.0)

    def test_missing_and_empty_query(self):
        self.assertIsNone(sm.find_text([], "我的任务"))
        self.assertIsNone(sm.find_text([(box(0, 0, 10, 10), "任务")], "  "))


class DashboardRowsTest(unittest.TestCase):
    # 一屏三行：两行有进度、一行是纯入口
    LINES = [
        (box(40, 300, 400, 350), "研发陪练"),
        (box(600, 305, 760, 350), "3/10"),
        (box(800, 300, 1000, 350), "前往答题"),
        (box(40, 400, 400, 450), "信息安全"),
        (box(600, 405, 760, 450), "10／10"),
        (box(800, 400, 1000, 450), "前往答题"),
        (box(40, 500, 400, 550), "合规知识"),
        (box(800, 500, 1000, 550), "去答题"),
    ]

    def test_rows_group_by_y_and_parse_progress(self):
        rows = sm.dashboard_rows(self.LINES)
        self.assertEqual(len(rows), 3)
        self.assertEqual([sm.progress_text(r) for r in rows],
                         ["3/10", "10/10", "?"])
        self.assertIn("研发陪练", rows[0].text)
        self.assertEqual(rows[0].done, 3)
        self.assertEqual(rows[0].total, 10)

    def test_action_button_is_the_right_most_hit(self):
        rows = sm.dashboard_rows(self.LINES)
        self.assertIsNotNone(rows[0].action)
        self.assertGreater(rows[0].action[0], 800)
        self.assertIsNotNone(rows[2].action)      # “去答题”也算动作

    def test_row_keeps_items_in_left_to_right_order(self):
        rows = sm.dashboard_rows(self.LINES)
        texts = [t for _b, t in rows[0].items]
        self.assertEqual(texts[0], "研发陪练")
        self.assertEqual(texts[-1], "前往答题")

    def test_progress_with_spaces_around_slash(self):
        lines = [(box(40, 300, 300, 350), "研发陪练"),
                 (box(320, 300, 480, 350), "3 / 10")]
        rows = sm.dashboard_rows(lines)
        self.assertEqual((rows[0].done, rows[0].total), (3, 10))

    def test_row_gap_is_adjustable(self):
        # 两行相差 60px：默认 40 聚不成一行，放宽到 70 就并成一行
        lines = [(box(40, 300, 300, 350), "研发陪练"),
                 (box(600, 360, 760, 410), "3/10")]
        self.assertEqual(len(sm.dashboard_rows(lines)), 2)
        merged = sm.dashboard_rows(lines, row_gap=70)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].done, 3)


class PickPendingTest(unittest.TestCase):
    def test_first_unfinished_row_wins(self):
        rows = sm.dashboard_rows(DashboardRowsTest.LINES)
        picked = sm.pick_pending(rows)
        self.assertEqual(picked.done, 3)
        self.assertIn("研发陪练", picked.text)

    def test_all_finished_yields_none(self):
        rows = [sm.Row(y=300, text="研发陪练 10/10", done=10, total=10),
                sm.Row(y=400, text="信息安全 5/5", done=5, total=5)]
        self.assertIsNone(sm.pick_pending(rows))

    def test_progress_rows_beat_plain_entries(self):
        # 第二条是“纯入口”行（有按钮没进度），但有进度的未完成行优先
        rows = [sm.Row(y=300, text="合规知识 去答题", action=(900.0, 320.0)),
                sm.Row(y=400, text="研发陪练 3/10", done=3, total=10,
                       action=(900.0, 420.0))]
        self.assertEqual(sm.pick_pending(rows).done, 3)

    def test_plain_entry_when_no_progress_at_all(self):
        rows = [sm.Row(y=300, text="每日一练 去答题", action=(900.0, 320.0))]
        self.assertIs(sm.pick_pending(rows), rows[0])

    def test_progress_row_without_button_is_skipped(self):
        """答题页顶部的题号「1/5」也是“进度”，但它不带按钮，不能当成任务。

        真机验收（S7.1）就这么撞上了：当前页是答题页时，`pick_pending`
        把「1单选题 1/5」挑了出来。仪表盘每行都有「前往答题」，没按钮的
        行不是仪表盘行，跳过去才安全。
        """
        rows = sm.dashboard_rows([
            (box(120, 340, 220, 392), "1单选题"),
            (box(900, 340, 1020, 392), "1/5"),
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].done, 1)
        self.assertIsNone(sm.pick_pending(rows))
        # 放宽到不要求按钮时仍能选中，说明只是“跳过”而不是“读不出”
        self.assertIs(sm.pick_pending(rows, require_action=False), rows[0])

    def test_row_flags(self):
        self.assertTrue(sm.Row(y=1, text="a", done=3, total=3).finished)
        self.assertFalse(sm.Row(y=1, text="a", done=2, total=3).finished)
        self.assertFalse(sm.Row(y=1, text="a").finished)
        self.assertTrue(sm.Row(y=1, text="a").pending is False)


class DHashTest(unittest.TestCase):
    def _frame(self, left, right):
        """左半与右半亮度不同的两色图；left/right 改变整体明暗分布。"""
        img = np.zeros((80, 80, 3), dtype="uint8")
        img[:, :40] = left
        img[:, 40:] = right
        return img

    def test_same_frame_is_zero_distance(self):
        frame = self._frame(10, 240)
        self.assertEqual(sm.distance(sm.dhash(frame), sm.dhash(frame)), 0)
        self.assertTrue(sm.is_stable(sm.dhash(frame), sm.dhash(frame)))

    def test_inverted_frame_is_far(self):
        left = sm.dhash(self._frame(10, 240))
        right = sm.dhash(self._frame(240, 10))
        self.assertGreater(sm.distance(left, right), sm.STABLE_DISTANCE)
        self.assertFalse(sm.is_stable(left, right))

    def test_flat_colors_have_no_bits(self):
        flat = np.full((40, 40, 3), 128, dtype="uint8")
        self.assertEqual(sm.dhash(flat), 0)

    def test_distance_is_symmetric_and_bounded(self):
        a, b = 0b1010, 0b0110
        self.assertEqual(sm.distance(a, b), sm.distance(b, a))
        self.assertEqual(sm.distance(a, b), 2)
        self.assertLessEqual(sm.distance(0, (1 << 64) - 1), 64)

    def test_tiny_change_stays_stable(self):
        base = self._frame(10, 240)
        tweaked = base.copy()
        tweaked[0:8, 0:8] = 200          # 角上一小块变化，像时间数字在跳
        self.assertTrue(sm.is_stable(sm.dhash(base), sm.dhash(tweaked)))


class LooksLoadingTest(unittest.TestCase):
    """“加载中...”是静止画面，dHash 判稳也挡不住，得靠词表。"""

    def test_loading_text_is_caught(self):
        self.assertTrue(sm.looks_loading([(box(500, 1200, 700, 1250), "加载中...")]))
        self.assertTrue(sm.looks_loading([(box(0, 0, 10, 10), "请稍候")]))

    def test_spaces_do_not_save_it(self):
        self.assertTrue(sm.looks_loading([(box(0, 0, 10, 10), "加 载 中")]))

    def test_normal_page_is_not_loading(self):
        self.assertFalse(sm.looks_loading([
            (box(40, 300, 400, 350), "研发陪练"),
            (box(600, 305, 760, 350), "3/10"),
        ]))
        self.assertFalse(sm.looks_loading([]))
        self.assertFalse(sm.looks_loading(None))


if __name__ == "__main__":
    unittest.main()
