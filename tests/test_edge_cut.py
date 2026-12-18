# -*- coding: utf-8 -*-
"""代码行贴屏幕右缘被切断的标注（真机 11-26 q005 的“无输出”错题）。

现场：`static void clear() { System.out.` 的右半截在屏幕外，AI 看到“没有
输出语句”就答“无输出”，标答是 Cleared。标注只加在发给 AI 的文本上，
导出的题干保持原样。
"""

import unittest

from app_state import RunConfig
from core.session import Session
from quiz_parser import edge_cut_lines
from tests.fakes import RecordingHooks

W, H = 1080, 2310


def run_config(**overrides):
    base = dict(prompt="请只回答案字母", ai_wait_ms=0, click_response_ms=0,
                step_ms=0, scroll_settle_ms=0, question_limit=0,
                save_records=False, save_shots=False, save_questions=False,
                auto_scroll=False)
    base.update(overrides)
    return RunConfig(**base)


def make_session():
    hooks = RecordingHooks()
    session = Session(None, run_config(), hooks, ocr=lambda frame: [])
    return session, hooks


def box(x0, y, x1, half=20.0):
    return [[x0, y - half], [x1, y - half], [x1, y + half], [x0, y + half]]


def line(text, x0, x1, y):
    return (box(x0, y, x1), text)


def q005_lines():
    """q005 的真实几何（1080×2310，OCR 框坐标取自现场跑）。"""
    return [
        line("单选题", 104, 260, 364),
        line("[题目：]在开发缓存系统时，以下代码片段", 81, 1001, 527),
        line("的输出是？", 80, 310, 597),
        line("复制", 868, 952, 707),
        line("java.", 742, 854, 710),
        line("public class Cache {", 367, 626, 792),
        line("static void clear() { System.out.", 535, 973, 856),
        line("public static void main(String[]", 680, 957, 919),
        line("Cache cache = null;", 652, 766, 983),
        line("cache.clear();", 368, 662, 1046),
    ]


class EdgeCutDetectTest(unittest.TestCase):
    def test_only_truncated_code_lines(self):
        """贴右缘 + 高 ASCII 占比 + 行尾没写完，三条同时成立才标。"""
        hints = edge_cut_lines(q005_lines(), W, H)
        self.assertEqual(["static void clear() { System.out.",
                          "public static void main(String[]"], hints)

    def test_chinese_wrap_line_not_marked(self):
        """中文题干自动换行的右边界也贴页边（0.93 屏宽），但不能当成缺字。"""
        lines = [line("[题目：]在Java多线程中，以下哪个关键字用于实现线程同步？"
                      "下列哪一个才是正确答案", 81, 1001, 526)]
        self.assertEqual([], edge_cut_lines(lines, W, H))

    def test_short_code_line_not_marked(self):
        """整行都在屏幕内的代码行（右边界 0.61 屏宽）不标。"""
        lines = [line("cache.clear();", 368, 662, 1046)]
        self.assertEqual([], edge_cut_lines(lines, W, H))


class EdgeCutMarkTest(unittest.TestCase):
    def test_marks_inside_ai_text_only(self):
        session, hooks = make_session()
        question = ("[单选题] 在开发缓存系统时，以下代码片段 的输出是？ "
                    "static void clear() { System.out. "
                    "public static void main(String[] Cache cache = null;")
        ai_text = session._mark_edge_cuts(question, q005_lines(), W, H)
        self.assertIn("System.out. …（屏幕右缘截断）", ai_text)
        self.assertIn("main(String[] …（屏幕右缘截断）", ai_text)
        self.assertNotIn("屏幕右缘截断", question)   # 原文本不动
        self.assertTrue(any("2 行代码" in m for m in hooks.logs), hooks.logs)

    def test_fallback_note_when_substring_missing(self):
        """长题滚动后题干是多屏拼接，子串对不上就退回末尾整体说明。"""
        session, hooks = make_session()
        ai_text = session._mark_edge_cuts("[单选题] 题干被改写过",
                                         q005_lines(), W, H)
        self.assertIn("右侧超出屏幕的部分", ai_text)
        self.assertTrue(any("末尾加说明" in m for m in hooks.logs), hooks.logs)

    def test_plain_question_untouched(self):
        session, hooks = make_session()
        lines = [line("[题目：]在Java多线程中，以下哪个关键字用于实现线程同步？",
                      81, 959, 526)]
        question = "[单选题] 在Java多线程中，以下哪个关键字用于实现线程同步？"
        self.assertEqual(question,
                         session._mark_edge_cuts(question, lines, W, H))
        self.assertEqual([], hooks.logs)


if __name__ == "__main__":
    unittest.main()
