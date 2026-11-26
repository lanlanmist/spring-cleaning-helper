# -*- coding: utf-8 -*-
"""S4.2：`core.vision.Vision` —— 真机夹具上的解析、判分页重认与日志出口。

这里不加载 OCR 引擎：注入的 `ocr` 只回答“这一帧能读出什么”，
所以既能拿真机 5 题的录制结果验证解析，又能精确构造“整页漏了那个 C”
的极端情形去验证标签行重认。
"""

import unittest

import numpy as np
from PIL import Image

from core.vision import (Vision, normalize_answer, question_key,
                         result_fingerprint)
from tests import load_replay
from tests.fakes import RecordingHooks

_FRAMES = {}


def frame_of(step):
    path = step["frame_path"]
    if path not in _FRAMES:
        with Image.open(path) as img:
            _FRAMES[path] = np.array(img.convert("RGB"))
    return _FRAMES[path]


def line(x0, y0, x1, y1, text):
    return ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], text)


def no_ocr(frame):
    """什么都不认出来的 OCR：让末行探针与竖带都空手而归。"""
    return []


class FixtureParseTest(unittest.TestCase):
    """真机 5 题：每张答题页都要解析出与 manifest 一致的字母。"""

    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.steps = load_replay()
        cls.w = cls.manifest["frame_w"]
        cls.h = cls.manifest["frame_h"]

    def test_each_question_page_parses_declared_letters(self):
        for step in self.steps:
            if step["role"] != "question":
                continue
            frame = frame_of(step)
            question, options = Vision(ocr=no_ocr).parse_page(
                frame, step["ocr_lines"], self.w, self.h)
            self.assertEqual(step["letters"], sorted(options),
                             f"第 {step['index']} 题的选项字母")
            self.assertTrue(question and question.strip(),
                            f"第 {step['index']} 题的题干不该为空")

    def test_result_page_state_and_answer(self):
        vision = Vision(ocr=no_ocr)
        for step in self.steps:
            if step["role"] != "result":
                continue
            state, target = vision.detect_state(step["ocr_lines"], self.h)
            self.assertEqual("result", state)
            self.assertIsNotNone(target)
            self.assertEqual(step["correct"],
                             vision.extract_correct_answer(step["ocr_lines"]))


class CorrectAnswerTest(unittest.TestCase):
    """判分页取答案：整页能读到就别再重认；读不到才裁标签行放大试。"""

    BOX = [[80, 300], [301, 300], [301, 340], [80, 340]]
    FRAME = np.zeros((2310, 1080, 3), dtype=np.uint8)

    def test_full_page_answer_skips_reread(self):
        calls = []
        vision = Vision(ocr=lambda frame: calls.append(1) or [])
        got = vision.correct_answer(self.FRAME,
                                    [line(80, 300, 301, 340, "正确答案：C")])
        self.assertEqual("C", got)
        self.assertEqual([], calls, "整页已读到答案就不该再跑一次 OCR")

    def test_label_band_reread_recovers_letter(self):
        hooks = RecordingHooks()
        shapes = []

        def ocr(frame):
            shapes.append(frame.shape)
            # 前两档（1x、2x）只有标签，3x 才连字母一起读出来
            if len(shapes) < 3:
                return [(self.BOX, "正确答案：")]
            return [([[0, 0], [40, 0], [40, 40], [0, 40]], "正确答案：C")]

        got = Vision(hooks=hooks, ocr=ocr).correct_answer(
            self.FRAME, [(self.BOX, "正确答案：")])
        self.assertEqual("C", got)
        self.assertEqual(3, len(shapes))          # 1x 失败 → 2x 失败 → 3x 成功
        self.assertIn("正确答案靠标签行重认取回：C（3x）", hooks.texts())

    def test_reread_gives_up_after_all_scales(self):
        hooks = RecordingHooks()
        calls = []
        got = Vision(hooks=hooks, ocr=lambda frame: calls.append(1) or [])\
            .correct_answer(self.FRAME, [(self.BOX, "正确答案：")])
        self.assertIsNone(got)
        self.assertEqual(4, len(calls), "1/2/3/6 四档都要试过")
        self.assertIn("标签行重认后仍未认出正确答案", hooks.texts())

    def test_no_label_line_returns_none(self):
        calls = []
        got = Vision(ocr=lambda frame: calls.append(1) or []).correct_answer(
            self.FRAME, [line(80, 300, 301, 340, "本次得分 80")])
        self.assertIsNone(got)
        self.assertEqual([], calls)

    def test_missing_frame_returns_none(self):
        vision = Vision(ocr=lambda frame: [])
        self.assertIsNone(vision.correct_answer(None,
                                                [(self.BOX, "正确答案：")]))


class TextHelperTest(unittest.TestCase):
    """从 session 收回来的三个纯文本函数。"""

    def test_normalize_answer(self):
        self.assertEqual("ABC", normalize_answer("c, a b、B"))
        self.assertEqual("", normalize_answer(None))

    def test_question_key_ignores_punctuation(self):
        first = question_key("关于“票据结算”，下列说法正确的是？",
                             {"A": {}, "B": {}})
        second = question_key("关于票据结算  下列说法正确的是",
                              {"A": {}, "B": {}})
        self.assertEqual(first, second)
        self.assertNotEqual(first, question_key("另一道题", {"A": {}, "B": {}}))

    def test_result_fingerprint_ignores_loading_mask(self):
        lines = [line(0, 0, 10, 10, "加载中，请稍候"),
                 line(0, 20, 900, 50, "关于票据结算下列说法正确的是")]
        self.assertEqual("A::关于票据结算下列说法正确的是",
                         result_fingerprint(lines, "A"))
        self.assertEqual(result_fingerprint(lines, "A"),
                         result_fingerprint([line(0, 60, 900, 90,
                                                  "关于票据结算下列说法正确的是")],
                                            "A"))

    def test_result_fingerprint_too_short_is_none(self):
        self.assertIsNone(result_fingerprint([line(0, 0, 10, 10, "通过")], "A"))
        self.assertIsNone(result_fingerprint([], "A"))


if __name__ == "__main__":
    unittest.main()
