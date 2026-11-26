# -*- coding: utf-8 -*-
"""选项被挤到屏底：真机 20261126 q004（代码填空题）三个选项正文全空。

q004 没有“查看提示”行，选项区只能按屏高 75% 截断；而代码块把 A/B/C
顶到屏高 81%~99%，这一刀把 zone 切成空，三个选项只剩槽位、没有文本，
AI 收到空选项只能瞎猜（答 C，标答 A）。

四张页都用几何造页直接喂 quiz_parser，不依赖截图与 OCR。
"""

import unittest

from quiz_parser import parse_question_page

W, H = 1080, 2310
MARKER_X = 114        # 字母框左沿（0.20×W=216 的竖带内）
TEXT_X = 222          # 选项正文左沿（竖带外，真机值）

SLOTS = [("A", 1882.1), ("B", 2115.0), ("C", 2277.4)]


def line(x0, y0, x1, y1, text):
    return ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], text)


def bottom_page():
    """q004 的几何：题面在顶部，代码块把选项压到 y≈1880/2115/2278。"""
    return [
        line(75, 336, 258, 366, "单选题"),
        line(83, 503, 997, 553, "[题目：]填空题：以下代码的输出结果是"),
        line(TEXT_X + 8, 1856, 959, 1905, "A:输出当前目录下的所有文件和文"),
        line(MARKER_X + 2, 1862, 158, 1901, "A."),
        line(TEXT_X + 7, 1922, 430, 1978, "件夹名称"),
        line(TEXT_X + 10, 2091, 958, 2138, "B：输出当前目录下的所有文件名称"),
        line(MARKER_X + 5, 2095, 161, 2135, "B."),
        line(TEXT_X + 11, 2255, 957, 2302, "C:输出当前目录下的所有文件夹名"),
    ]


class BottomOptionTest(unittest.TestCase):
    """有竖带槽位时，选项区不能按固定屏高比例把正文切掉。"""

    def test_slot_hint_keeps_bottom_option_text(self):
        _, options = parse_question_page(bottom_page(), W, H,
                                         slot_hint=SLOTS)
        self.assertEqual(sorted(options), ["A", "B", "C"])
        for letter in "ABC":
            self.assertTrue(options[letter]["text"], f"{letter} 文本为空")
        self.assertEqual(options["A"]["text"].replace(" ", ""),
                         "输出当前目录下的所有文件和文件夹名称")
        self.assertEqual(options["B"]["text"], "输出当前目录下的所有文件名称")
        self.assertIn("文件夹名", options["C"]["text"])

    def test_positions_still_come_from_slots(self):
        """放宽只多收文本；点击坐标仍取竖带槽位。"""
        _, options = parse_question_page(bottom_page(), W, H,
                                         slot_hint=SLOTS)
        self.assertAlmostEqual(options["A"]["pos"][1], 1882.1, places=1)
        self.assertAlmostEqual(options["C"]["pos"][1], 2277.4, places=1)

    def test_without_slot_hint_still_empty(self):
        """第一遍没有槽位仍是空选项——由 parse_page 重扫竖带再解析。"""
        _, options = parse_question_page(bottom_page(), W, H)
        self.assertEqual(options, {})

    def test_hint_line_still_bounds_zone(self):
        """有“查看提示”时仍以它为界，提示下方的按钮不并入选项。"""
        page = [
            line(75, 336, 258, 366, "判断题"),
            line(83, 503, 997, 553, "[题目：]final方法可以被重载。"),
            line(MARKER_X + 2, 700, 158, 740, "A."),
            line(TEXT_X + 8, 700, 900, 740, "正确"),
            line(MARKER_X + 2, 860, 158, 900, "B."),
            line(TEXT_X + 8, 860, 900, 900, "错误"),
            line(821, 1000, 1001, 1040, "查看提示"),
            line(300, 1100, 700, 1140, "提交"),
        ]
        _, options = parse_question_page(page, W, H,
                                         slot_hint=[("A", 720), ("B", 880)])
        texts = "".join(info["text"] for info in options.values())
        self.assertIn("正确", texts)
        self.assertNotIn("提交", texts)


if __name__ == "__main__":
    unittest.main()
