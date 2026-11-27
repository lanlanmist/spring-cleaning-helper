# -*- coding: utf-8 -*-
"""S6b-4：题干代码块的「复制」按钮识别与发题文本拼装（不碰手机、不碰剪贴板）。

真机背景：题库 App 的代码块不换行，超出屏幕右缘的部分 OCR 看不到，
豆包因此答“题目不完整”。代码块右上角的「复制」按钮能拿回完整原文。
"""

import unittest

from core import codeblock

FRAME_W = 1000


def line(y, text, x=0, width=200):
    return ([[x, y], [x + width, y], [x + width, y + 20], [x, y + 20]], text)


class FindCopyButtonsTest(unittest.TestCase):
    """认按钮：整行就是“复制/拷贝/Copy/复制代码”，且贴屏幕右侧。"""

    def test_right_side_button_is_found(self):
        buttons = codeblock.find_copy_buttons(
            [line(100, "复制", x=800, width=120)], FRAME_W)
        self.assertEqual([((860, 110), "复制")], buttons)

    def test_copy_word_inside_question_is_not_a_button(self):
        """题干正文里的“点击复制按钮”不能被当成按钮。"""
        self.assertEqual(
            [], codeblock.find_copy_buttons([line(100, "点击复制按钮", x=800)],
                                            FRAME_W))

    def test_left_side_word_copy_is_ignored(self):
        """短行“复制”出现在左侧时也不点：按钮在代码块右上角。"""
        self.assertEqual(
            [], codeblock.find_copy_buttons([line(100, "复制", x=10)], FRAME_W))

    def test_english_and_trailing_punctuation_are_accepted(self):
        buttons = codeblock.find_copy_buttons(
            [line(100, "Copy ", x=800), line(200, "复制.", x=800)], FRAME_W)
        self.assertEqual(["Copy", "复制."], [text for _pos, text in buttons])

    def test_sorted_top_to_bottom(self):
        lines = [line(400, "复制", x=800), line(100, "复制", x=800)]
        self.assertEqual([110, 410],
                         [pos[1] for pos, _text in
                          codeblock.find_copy_buttons(lines, FRAME_W)])

    def test_empty_input(self):
        self.assertEqual([], codeblock.find_copy_buttons([], FRAME_W))
        self.assertEqual([], codeblock.find_copy_buttons(None, FRAME_W))


class ComposeTest(unittest.TestCase):
    """拼发题文本：原题干 + 说明 + 代码块原文；没有原文时一个字都不动。"""

    def test_no_blocks_returns_original(self):
        self.assertEqual("题干", codeblock.compose("题干", []))
        self.assertEqual("题干", codeblock.compose("题干", ["  ", ""]))

    def test_single_block_appends_note_and_code(self):
        text = codeblock.compose(
            "执行以下SQL语句，查询结果将是什么？",
            ["SELECT * FROM employees WHERE salary > 10000;"])
        self.assertTrue(text.startswith("执行以下SQL语句，查询结果将是什么？\n"))
        self.assertIn(codeblock.CODE_NOTE, text)
        self.assertTrue(text.endswith("> 10000;"))

    def test_multiple_blocks_are_numbered(self):
        text = codeblock.compose("题干", ["int a;", "int b;"])
        self.assertIn(codeblock.CODE_HEAD % 1, text)
        self.assertIn(codeblock.CODE_HEAD % 2, text)

    def test_edge_tips_are_removed_when_code_is_known(self):
        """拿到完整原文后，“被屏幕右缘截断”的标注必须撤掉。"""
        question = "SELECT * FROM employees WHERE salary …（屏幕右缘截断）"
        text = codeblock.compose(question, ["SELECT 1;"], (" …（屏幕右缘截断）",))
        self.assertNotIn("屏幕右缘截断", text)
        self.assertIn("SELECT 1;", text)


if __name__ == "__main__":
    unittest.main()
