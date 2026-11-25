# -*- coding: utf-8 -*-
"""竖带宽度自适应：取舍规则与"正常页面不额外跑 OCR"两条底线。

用假 OCR 回调按宽度返回预置结果，不读图、不加载引擎，毫秒级跑完。
屏宽取 1000px，三档即 200 / 260 / 140，数字好对。
"""

import unittest

import numpy as np

from core.band import (band_widths, expected_slots, letters_continuous,
                       needs_tail_probe, next_slot_span, options_complete,
                       pick_band_slots, prefer_new, probe_tail_slot, row_gap,
                       slots_complete)
from layout_profile import DEFAULT_LAYOUT

W = 1000
BASE, WIDE, NARROW = 200, 260, 140


def slot(letter, y):
    """竖带 OCR 里的一条槽位框（4 点，y 为行中心）。"""
    return ([[80, y - 20], [180, y - 20], [180, y + 20], [80, y + 20]], letter)


def slots(*letters, gap=60):
    return [slot(ch, 100 + i * gap) for i, ch in enumerate(letters)]


def fake_ocr(table):
    """按传入宽度返回预置结果，并记录调用过的宽度。"""
    calls = []

    def ocr(band_w):
        calls.append(band_w)
        return table.get(band_w)

    return ocr, calls


class BandWidthsTest(unittest.TestCase):

    def test_widths_follow_layout_order(self):
        self.assertEqual([BASE, WIDE, NARROW], band_widths(W))

    def test_duplicate_widths_collapsed(self):
        """屏宽很小时各档会折算成同一像素宽度，不应重复尝试。"""
        self.assertEqual([2, 1], band_widths(10), "0.20 与 0.26 同宽，只留一份")


class SlotsCompleteTest(unittest.TestCase):

    def test_continuous_from_a(self):
        self.assertTrue(slots_complete([("A", 100), ("B", 160)]))
        self.assertTrue(slots_complete([("A", 100), ("B", 160), ("C", 220)]))

    def test_incomplete_cases(self):
        self.assertFalse(slots_complete([]), "空槽位不算完整")
        self.assertFalse(slots_complete([("A", 100)]), "只有一个不算完整")
        self.assertFalse(slots_complete([("A", 100), ("C", 220)]), "缺 B 不算完整")
        self.assertFalse(slots_complete([("B", 100), ("C", 160)]), "不从 A 起不算完整")


class ExpectedSlotsTest(unittest.TestCase):

    def test_true_false_page_wants_two(self):
        """判断题只有正确/错误两个槽位，多跑一次竖带纯属浪费。"""
        self.assertEqual(2, expected_slots("[判断题] 以下说法是否正确 A. 正确 B. 错误"))

    def test_others_want_four(self):
        self.assertEqual(4, expected_slots("[单选题] 以下哪个正确"))
        self.assertEqual(4, expected_slots("[多选题] 以下哪些正确"))
        self.assertEqual(4, expected_slots(None))


class OptionsCompleteTest(unittest.TestCase):

    def test_four_continuous_is_complete(self):
        self.assertTrue(options_complete({"A": 1, "B": 2, "C": 3, "D": 4},
                                         "[单选题] 题干"))

    def test_truncated_two_is_not_complete(self):
        """3.0b 金标的失手场景：AB 本身连续，但题干是四选一。"""
        self.assertFalse(options_complete({"A": 1, "B": 2}, "[单选题] 题干"))

    def test_gap_is_not_complete(self):
        self.assertFalse(options_complete(
            {"A": 1, "B": 2, "C": 3, "E": 4}, "[单选题] 题干"))

    def test_true_false_two_is_complete(self):
        self.assertTrue(options_complete({"A": 1, "B": 2}, "[判断题] 题干"))

    def test_empty_is_not_complete(self):
        self.assertFalse(options_complete({}, "[单选题] 题干"))


class PreferNewTest(unittest.TestCase):

    def test_more_letters_wins(self):
        self.assertTrue(prefer_new({"A": 1, "B": 2},
                                   {"A": 1, "B": 2, "C": 3, "D": 4}))
        self.assertFalse(prefer_new({"A": 1, "B": 2, "C": 3, "D": 4},
                                    {"A": 1, "B": 2}))

    def test_same_count_prefers_continuous(self):
        self.assertTrue(prefer_new({"A": 1, "B": 2, "D": 3},
                                   {"A": 1, "B": 2, "C": 3}))
        self.assertFalse(prefer_new({"A": 1, "B": 2, "C": 3},
                                    {"A": 1, "B": 2, "D": 3}))

    def test_same_letters_keeps_old(self):
        """完全一样时不要白换（保留全屏的点击坐标）。"""
        self.assertFalse(prefer_new({"A": 1, "B": 2}, {"A": 9, "B": 8}))


class LettersContinuousTest(unittest.TestCase):

    def test_from_a(self):
        self.assertTrue(letters_continuous("ABCD"))
        self.assertTrue(letters_continuous("AB"))

    def test_not_from_a_or_gap(self):
        self.assertFalse(letters_continuous("BC"))
        self.assertFalse(letters_continuous("ABD"))
        self.assertFalse(letters_continuous("A"))


class TailProbeGeometryTest(unittest.TestCase):

    def test_row_gap_is_median(self):
        self.assertEqual(100, row_gap([100, 200, 300]))
        self.assertEqual(100, row_gap([100, 200, 300, 900]), "异常大间距不该影响中位数")

    def test_row_gap_needs_two_rows(self):
        self.assertIsNone(row_gap([100]))
        self.assertIsNone(row_gap([]))
        self.assertIsNone(row_gap([100, 100]), "行距为 0 视为拿不到")

    def test_span_sits_below_last_row(self):
        top, bottom = next_slot_span([100, 200, 300], 1000)
        self.assertEqual((350, 450), (top, bottom))
        self.assertGreater(top, 300, "必须避开末行，否则探针只会读到自己")

    def test_span_clipped_or_out_of_page(self):
        self.assertEqual((950, 1000), next_slot_span([800, 900], 1000))
        self.assertIsNone(next_slot_span([900, 1000], 1000), "末行贴底就没得探")

    def test_needs_probe_by_type(self):
        self.assertTrue(needs_tail_probe("[单选题] 题干"))
        self.assertTrue(needs_tail_probe("[多选题] 题干"))
        self.assertFalse(needs_tail_probe("[判断题] 题干"), "判断题永远不会出第三项")


class ProbeTailSlotTest(unittest.TestCase):
    """一行高的条带重认：只认“已有字母之外”的字母。"""

    OPTS = {"A": {"pos": (50, 100)}, "B": {"pos": (50, 200)},
            "C": {"pos": (50, 300)}, "D": {"pos": (50, 400)}}

    def probe(self, text):
        frame = np.full((800, W, 3), 255, dtype=np.uint8)
        ocr = lambda _img: [([[0, 0], [10, 0], [10, 10], [0, 10]], text)]
        return probe_tail_slot(ocr, frame, W, 800, self.OPTS)

    def test_new_letter_means_more_slots(self):
        self.assertTrue(self.probe("E."))
        self.assertTrue(self.probe("E"), "裸字母也算")

    def test_known_letter_is_not_evidence(self):
        """末行被盖进条带时只会读到自己，不能算错（否则每页都重扫竖带）。"""
        self.assertFalse(self.probe("D."))
        self.assertFalse(self.probe("A"))

    def test_noise_text_is_not_evidence(self):
        self.assertFalse(self.probe("查看提示"))
        self.assertFalse(self.probe("可"), "空白区被误识成汉字很常见")

    def test_empty_ocr_means_no_more_slots(self):
        frame = np.full((800, W, 3), 255, dtype=np.uint8)
        self.assertFalse(probe_tail_slot(lambda _i: [], frame, W, 800, self.OPTS))


class PickBandSlotsTest(unittest.TestCase):

    def test_base_width_ok_runs_once(self):
        """正常页面：基准档就完整，不应再跑宽/窄档。"""
        ocr, calls = fake_ocr({BASE: slots("A", "B", "C", "D")})
        got, width = pick_band_slots(ocr, W)
        self.assertEqual(BASE, width)
        self.assertEqual(["A", "B", "C", "D"], [ch for ch, _ in got])
        self.assertEqual([BASE], calls)

    def test_widen_when_letters_clipped(self):
        """字母被基准档切掉：只认出 A，加宽一档补齐。"""
        ocr, calls = fake_ocr({BASE: slots("A"), WIDE: slots("A", "B", "C", "D")})
        got, width = pick_band_slots(ocr, W)
        self.assertEqual(WIDE, width)
        self.assertEqual(["A", "B", "C", "D"], [ch for ch, _ in got])
        self.assertEqual([BASE, WIDE], calls)

    def test_narrow_when_body_merged_into_band(self):
        """正文并入竖带导致丢 C：加宽无效，收窄才完整。"""
        ocr, calls = fake_ocr({BASE: slots("A", "B", "D"),
                               WIDE: slots("A", "B", "D"),
                               NARROW: slots("A", "B", "C", "D")})
        got, width = pick_band_slots(ocr, W)
        self.assertEqual(NARROW, width)
        self.assertEqual(["A", "B", "C", "D"], [ch for ch, _ in got])
        self.assertEqual([BASE, WIDE, NARROW], calls)

    def test_no_early_return_on_single_slot(self):
        """基准档只认出一个字母时必须继续试，不能直接拿它当结果。"""
        ocr, calls = fake_ocr({BASE: slots("A"), NARROW: slots("A", "B", "C")})
        got, width = pick_band_slots(ocr, W)
        self.assertEqual(NARROW, width)
        self.assertEqual(3, len(got))
        self.assertEqual([BASE, WIDE, NARROW], calls)

    def test_all_fail_keeps_richest(self):
        """三档都不完整：取槽位最多的一档，而不是空手而归。"""
        ocr, _ = fake_ocr({BASE: slots("A", "B", "D"), NARROW: slots("A")})
        got, width = pick_band_slots(ocr, W)
        self.assertEqual(BASE, width)
        self.assertEqual(["A", "B", "D"], [ch for ch, _ in got])

    def test_all_empty(self):
        ocr, calls = fake_ocr({})
        got, width = pick_band_slots(ocr, W)
        self.assertEqual([], got)
        self.assertEqual(BASE, width)
        self.assertEqual([BASE, WIDE, NARROW], calls)

    def test_default_layout_used(self):
        self.assertIn(DEFAULT_LAYOUT.option_band_ratio,
                      DEFAULT_LAYOUT.option_band_tries,
                      "基准宽度必须在尝试序列里，否则正常页面会多跑一次")


class BandShortCircuitTest(unittest.TestCase):
    """全屏一个选项都没有时，竖带读到一个字母就该收手。

    3.2 实测 1440x3200 的长题：三档都只读到 A，却跑满三档共 10.8s；下一帧
    滚动后本来就会重来。
    """

    def test_no_options_and_single_slot_stops(self):
        ocr, calls = fake_ocr({BASE: slots("A"), WIDE: slots("A"),
                               NARROW: slots("A")})
        got, width = pick_band_slots(ocr, W, known=0)
        self.assertEqual(BASE, width)
        self.assertEqual(["A"], [ch for ch, _ in got])
        self.assertEqual([BASE], calls, "换档重做同一件事，必须省掉")

    def test_known_options_keep_trying_widths(self):
        """全屏已认出选项时，竖带多一个字母也是收益，不能提前收。"""
        ocr, calls = fake_ocr({BASE: slots("A"), WIDE: slots("A", "B", "C")})
        got, _width = pick_band_slots(ocr, W, known=2)
        self.assertEqual(3, len(got))
        self.assertEqual([BASE, WIDE], calls)

    def test_unknown_keeps_old_behaviour(self):
        """不传 known（None）时保持旧行为：单槽位也继续试档。"""
        ocr, calls = fake_ocr({BASE: slots("A"), NARROW: slots("A", "B", "C")})
        got, _width = pick_band_slots(ocr, W)
        self.assertEqual(3, len(got))
        self.assertEqual([BASE, WIDE, NARROW], calls)

    def test_empty_first_band_still_tries_wider(self):
        """基准档什么都没读出：不能当成“信息不足”，必然要加宽再试。"""
        ocr, calls = fake_ocr({WIDE: slots("A", "B", "C", "D")})
        got, width = pick_band_slots(ocr, W, known=0)
        self.assertEqual(WIDE, width)
        self.assertEqual(4, len(got))
        self.assertEqual([BASE, WIDE], calls)


if __name__ == "__main__":
    unittest.main()
