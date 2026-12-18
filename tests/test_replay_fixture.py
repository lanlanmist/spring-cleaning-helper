# -*- coding: utf-8 -*-
"""S4.0 真机 5 题序列夹具的自检。

夹具本身是「一次真实运行的完整录像」：10 帧（每题一张答题页 + 一张判分页）
加各自录下的 OCR 结果。这里断言的事只有一件——**录像没有录错**：

- 帧文件在、尺寸与 manifest 一致；
- 录下的 OCR 行判出的状态与 manifest 声明相同（状态判错就整段回放失真）；
- 答题页解析出的字母、题型与 manifest 相同，判分页读出的正确答案相同；
- 同一题的答题页与判分页对同一组选项/答案（两帧各自独立录制，能互证）；
- AI 模拟答案只落在已有选项里（否则测试会去点不存在的字母）。

否则 S4.1 用这套夹具跑通 5 题时，测的就不是产品逻辑，而是错误的录像。
"""

import os
import unittest

from PIL import Image

from app_state import STATE_QUESTION, STATE_RESULT
from core.exporter import split_question
from core.state import detect_state, extract_correct_answer
from quiz_parser import parse_question_page
from tests import load_replay

STEPS_PER_QUESTION = ("question", "result")


class ReplayManifestTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.steps = load_replay()
        cls.by_index = {}
        for step in cls.steps:
            cls.by_index.setdefault(step["index"], {})[step["role"]] = step

    def test_manifest_shape(self):
        self.assertEqual(5, len(self.by_index))
        self.assertEqual("batch-20261125_175902", self.manifest["name"])
        self.assertEqual(10, len(self.steps))
        # 一轮一页，且严格按「题面 → 判分页」交错，回放时帧序才有意义
        self.assertEqual(
            [(i, role) for i in range(1, 6) for role in STEPS_PER_QUESTION],
            [(s["index"], s["role"]) for s in self.steps])

    def test_frames_exist_and_sized(self):
        size = (self.manifest["frame_w"], self.manifest["frame_h"])
        for step in self.steps:
            with self.subTest(index=step["index"], role=step["role"]):
                self.assertTrue(os.path.isfile(step["frame_path"]),
                                step["frame_path"])
                with Image.open(step["frame_path"]) as img:
                    self.assertEqual(size, img.size)

    def test_ocr_recording_matches_frame(self):
        """录 OCR 时用的就是这一张图，尺寸不同说明张冠李戴。"""
        size = (self.manifest["frame_w"], self.manifest["frame_h"])
        for step in self.steps:
            fixture = step["ocr_fixture"]
            with self.subTest(index=step["index"], role=step["role"]):
                self.assertEqual(size, (fixture["frame_w"], fixture["frame_h"]))
                self.assertTrue(fixture["shot"].endswith(
                    os.path.basename(step["frame"])))

    def test_state_matches_declaration(self):
        for step in self.steps:
            with self.subTest(index=step["index"], role=step["role"]):
                state, _ = detect_state(step["ocr_lines"],
                                        self.manifest["frame_h"])
                self.assertEqual(step["state"], state)

    def test_question_steps_parse_as_declared(self):
        for step in (s for s in self.steps if s["role"] == "question"):
            with self.subTest(index=step["index"]):
                question, options = parse_question_page(
                    step["ocr_lines"], self.manifest["frame_w"],
                    self.manifest["frame_h"])
                self.assertEqual(step["letters"], sorted(options))
                self.assertEqual(step["qtype"], split_question(question)[0])
                # 选项字母必须从 A 起连续，否则回放会走长题滚动分支
                self.assertEqual(
                    list("ABCD"[:len(options)]), sorted(options))

    def test_result_steps_read_declared_answer(self):
        for step in (s for s in self.steps if s["role"] == "result"):
            with self.subTest(index=step["index"]):
                self.assertEqual(step["correct"],
                                 extract_correct_answer(step["ocr_lines"]))

    def test_ai_answer_within_options(self):
        for step in (s for s in self.steps if s["role"] == "question"):
            with self.subTest(index=step["index"]):
                answered = {c for c in step["ai_answer"] if c in "ABCDEFGH"}
                self.assertTrue(answered)
                self.assertLessEqual(answered, set(step["letters"]))

    def test_question_and_result_agree(self):
        """同题两帧独立录制：答案字母应一致，且判分页能读出答案。"""
        for index, pair in self.by_index.items():
            with self.subTest(index=index):
                self.assertEqual(pair["question"]["correct"],
                                 pair["result"]["correct"])
                self.assertTrue(pair["result"]["correct"])
                self.assertEqual(STATE_QUESTION, pair["question"]["state"])
                self.assertEqual(STATE_RESULT, pair["result"]["state"])


if __name__ == "__main__":
    unittest.main()
