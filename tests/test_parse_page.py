# -*- coding: utf-8 -*-
"""答题页解析的「要不要补竖带」门槛：不读图、不加载引擎。

背景（S3 3.0b 金标）：竖带单独 OCR 在几张题上都能稳定读出 A,B,C,D，
但 `parse_page` 原来的门槛是「字母连续且≥2 就提前返回」——截断的 AB
本身就是连续的，于是竖带压根没被调用，选项就永远少两个。这里用假 OCR
结果把门槛钉死，防止以后又退回去。

S4.2 起被测对象是 `core.vision.Vision`，用例语义一字未改（旧 `VisionMixin`
已随 S5.5b 删除）。

第二道门槛（末行探针）：凑满 4 个也只当下限——题库以后可能出五选一，
所以还要裁一条一行高的条带确认末行下方真的没了。
"""

import unittest

import numpy as np

from core.vision import Vision

W, H = 1000, 2000
MARKER_X = 20             # 选项前缀框：落在 0.20×W=200 的竖带内
CONTENT_X = 260           # 选项正文：竖带外，否则会被当成前缀行
FRAME = np.zeros((H, W, 3), dtype=np.uint8)   # 探针会真的裁它，给个真数组


def line(x0, y0, x1, y1, text):
    return ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], text)


def page(letters, qtype="单选题"):
    """造一页 OCR：题型标签 + 题目锚点 + 若干选项行 + 查看提示。"""
    rows = [line(20, 100, 200, 130, qtype),
            line(20, 200, 900, 230, "[题目：以下选项中哪一个是正确的]")]
    y = 400
    for ch in letters:
        rows.append(line(MARKER_X, y, MARKER_X + 20, y + 30, ch + "."))
        rows.append(line(CONTENT_X, y, 900, y + 30, "选项内容" + ch))
        y += 100
    rows.append(line(700, y + 60, 900, y + 90, "查看提示"))
    return rows


def slots(*letters, top=400, gap=100):
    """竖带直读出的槽位 [(字母, 行中心 y), ...]。"""
    return [(ch, top + i * gap) for i, ch in enumerate(letters)]


class _Stub(Vision):
    """只提供 `parse_page` 依赖的两个外部能力：竖带槽位与条带探针。"""

    def __init__(self, band_slots=(), tail_texts=()):
        super().__init__()
        self._slots = list(band_slots)
        self._tail = list(tail_texts)
        self.slot_calls = 0
        self.tail_calls = 0
        self.known = []

    def detect_slots(self, frame, frame_w, known=0):
        self.slot_calls += 1
        self.known.append(known)
        return list(self._slots)

    def ocr_frame(self, frame):
        """末行探针的假 OCR：返回预设文本（忽略传入的条带图）。"""
        self.tail_calls += 1
        return [([[0, 0], [10, 0], [10, 10], [0, 10]], t) for t in self._tail]


def parse(ocr_lines, band_slots=(), tail_texts=(), qtype="单选题"):
    stub = _Stub(band_slots, tail_texts)
    _q, options = stub.parse_page(FRAME, ocr_lines, W, H)
    return "".join(sorted(options)), stub


class ParsePageGateTest(unittest.TestCase):

    def test_four_letters_skip_band(self):
        """全屏就拿齐四个字母：不应再付一次竖带 OCR。"""
        got, stub = parse(page("ABCD"))
        self.assertEqual("ABCD", got)
        self.assertEqual(0, stub.slot_calls)

    def test_truncated_two_still_asks_band(self):
        """AB 连续但不是“齐了”：必须去问竖带（3.0b 的失手点）。"""
        got, stub = parse(page("AB"), slots("A", "B", "C", "D"))
        self.assertEqual("ABCD", got)
        self.assertEqual(1, stub.slot_calls)

    def test_true_false_page_skip_band(self):
        """判断题本来就两个选项，不该为了凑四个多跑一次竖带。"""
        got, stub = parse(page("AB", qtype="判断题"), slots("A", "B"))
        self.assertEqual("AB", got)
        self.assertEqual(0, stub.slot_calls)

    def test_band_not_better_keeps_full_screen(self):
        """竖带也只读到 AB：保持全屏结果（点击坐标沿用全屏的）。"""
        got, stub = parse(page("AB"), slots("A", "B"))
        self.assertEqual("AB", got)
        self.assertEqual(1, stub.slot_calls)

    def test_band_partial_improvement_adopted(self):
        """竖带多读出一个 C 也算更好，先拿到再说。"""
        got, _stub = parse(page("AB"), slots("A", "B", "C"))
        self.assertEqual("ABC", got)

    def test_no_slots_keeps_full_screen(self):
        """竖带什么都没读出来：不能把结果清空。"""
        got, stub = parse(page("AB"), slots())
        self.assertEqual("AB", got)
        self.assertEqual(1, stub.slot_calls)

    def test_five_letters_is_complete(self):
        """五选一页面上全屏已拿到 5 个字母，也算齐。"""
        got, stub = parse(page("ABCDE"))
        self.assertEqual("ABCDE", got)
        self.assertEqual(0, stub.slot_calls)

    def test_full_screen_option_count_reaches_band(self):
        """全屏已认出的选项数要传给竖带：长题只露一个字母时靠它提前收手。"""
        _got, stub = parse(page("AB"), slots("A", "B", "C", "D"))
        self.assertEqual([2], stub.known)

    def test_zero_options_still_reaches_band(self):
        """全屏一个选项都没认出（0 个）也要如实告知——这是短路的唯一依据。"""
        _got, stub = parse(page(""))
        self.assertEqual([0], stub.known)


class ParsePageTailProbeTest(unittest.TestCase):
    """凑满 4 个之后还要确认末行下方真的没东西（题库以后可能出五选一）。"""

    def test_no_tail_letter_keeps_four(self):
        got, stub = parse(page("ABCD"), tail_texts=[])
        self.assertEqual("ABCD", got)
        self.assertEqual(1, stub.tail_calls, "凑满 4 个也要探一次")
        self.assertEqual(0, stub.slot_calls, "没探出新字母就不该重扫竖带")

    def test_tail_letter_triggers_band(self):
        """末行下方冒出一个 E：说明全屏漏了第五项，重扫竖带把它补回来。"""
        got, stub = parse(page("ABCD"), slots("A", "B", "C", "D", "E"),
                          tail_texts=["E."])
        self.assertEqual("ABCDE", got)
        self.assertEqual(1, stub.tail_calls)
        self.assertEqual(1, stub.slot_calls)

    def test_tail_repeating_last_letter_is_not_evidence(self):
        """条带盖住了末行，只会读到自己——不能当成“还有第五个”。"""
        got, stub = parse(page("ABCD"), tail_texts=["D."])
        self.assertEqual("ABCD", got)
        self.assertEqual(0, stub.slot_calls)

    def test_true_false_page_never_probes(self):
        """判断题永远是两项，探它只是白花钱。"""
        got, stub = parse(page("AB", qtype="判断题"), tail_texts=["C."])
        self.assertEqual("AB", got)
        self.assertEqual(0, stub.tail_calls)
        self.assertEqual(0, stub.slot_calls)


if __name__ == "__main__":
    unittest.main()
