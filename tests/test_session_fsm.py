# -*- coding: utf-8 -*-
"""S4.1：Session 用真机 5 题夹具跑通一整轮（不碰手机、不跑 OCR、秒级）。

断言的重点不是“日志好看”，而是**动作序列**：什么状态下点了哪个坐标、
点了几次、判分页有没有重复计数。所以期望值由夹具独立算一遍
（`parse_question_page` 的选项坐标 + `detect_state` 的按钮中心），
再与 `FakeAdb.taps` 逐项对齐——夹具算错或 Session 点错都会当场挂。
"""

import unittest

import numpy as np
from PIL import Image

from app_state import RunConfig
from core.session import Session
from core.state import detect_state
from quiz_parser import parse_question_page
from tests import load_replay
from tests.fakes import FakeAdb, FakeClock, RecordingHooks


def run_config(**overrides):
    base = dict(prompt="请只回答案字母", ai_wait_ms=0, click_response_ms=0,
                step_ms=0, scroll_settle_ms=0, question_limit=0,
                save_records=False, save_shots=False, save_questions=False,
                auto_scroll=False)
    base.update(overrides)
    return RunConfig(**base)


_FRAMES = {}       # 一张 png 解一次就够：10 张 1080x2310 每测都解一遍太浪费


def frame_of(step):
    path = step["frame_path"]
    if path not in _FRAMES:
        with Image.open(path) as img:
            _FRAMES[path] = np.array(img.convert("RGB"))
    return _FRAMES[path]


def load_frames(steps):
    return [frame_of(step) for step in steps]


def make_ocr(steps):
    """帧字节 → 录好的 OCR 行；不认识的帧（竖带裁剪等）返回空。"""
    by_bytes = {frame_of(step).tobytes(): step["ocr_lines"]
                for step in steps}

    def ocr(frame):
        return by_bytes.get(np.asarray(frame).tobytes(), [])

    return ocr


def make_answerer(manifest, steps):
    """题干 → 该题 AI 应回的答案（来自 manifest 的 ai_answer）。"""
    table = {}
    for step in steps:
        if step["role"] != "question":
            continue
        question, _ = parse_question_page(step["ocr_lines"],
                                          manifest["frame_w"],
                                          manifest["frame_h"])
        table[question] = step["ai_answer"]

    def answerer(question_text, options, miss=0):
        return table.get(question_text)

    return answerer


def expected_taps(manifest, steps):
    """夹具自己算一遍“这一轮应该点哪”：答题页点选项，判分页点按钮。"""
    taps = []
    for step in steps:
        if step["role"] == "question":
            _, options = parse_question_page(step["ocr_lines"],
                                             manifest["frame_w"],
                                             manifest["frame_h"])
            for ch in step["ai_answer"]:
                if ch not in "ABCDEFGH":       # "A,B,C,D" 里的逗号跳过
                    continue
                pos = options[ch]["pos"]
                taps.append((int(pos[0]), int(pos[1])))
        else:
            _, target = detect_state(step["ocr_lines"], manifest["frame_h"])
            taps.append((int(target[0]), int(target[1])))
    return taps


class FiveQuestionRunTest(unittest.TestCase):
    """整段序列：10 轮（题面/判分页各 5 次）跑完 5 题。"""

    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.steps = load_replay()

    def setUp(self):
        self.clock = FakeClock()
        self.adb = FakeAdb(load_frames(self.steps))
        self.hooks = RecordingHooks()
        self.session = Session(
            self.adb, run_config(), self.hooks,
            ocr=make_ocr(self.steps),
            answerer=make_answerer(self.manifest, self.steps),
            clock=self.clock.now, waiter=self.clock.advance)
        self.stub_submit()

    def stub_submit(self):
        """回放镜头里没有“提交中”那一帧，提交轮询会在下一帧（判分页）上
        立即返回 True；打桩以保持“10 步 = 5 题”的回放语义，真实轮询
        行为见 tests/test_session_flow.py。
        """
        self.session._wait_and_submit = lambda timeout_s: True

    def test_runs_five_questions(self):
        answered = self.session.run(max_rounds=len(self.steps))
        self.assertEqual(5, answered)
        self.assertEqual({"answered": 5}, self.session.stats)
        self.assertEqual([1, 2, 3, 4, 5],
                         [s["answered"] for s in self.hooks.stats])
        self.assertIn("本次共完成 5 题", self.hooks.texts())

    def test_taps_match_expected_sequence(self):
        self.session.run(max_rounds=len(self.steps))
        self.assertEqual(expected_taps(self.manifest, self.steps),
                         self.adb.taps)

    def test_state_sequence_and_frame_roles(self):
        self.session.run(max_rounds=len(self.steps))
        self.assertEqual([(s["state"], None if i == 0 else
                           self.steps[i - 1]["state"])
                          for i, s in enumerate(self.steps)],
                         self.hooks.states)
        self.assertEqual([s["state"] for s in self.steps],
                         [role for role, _ in self.hooks.frames])
        self.assertEqual((2310, 1080, 3), self.hooks.frames[0][1])

    def test_answer_comparison_logged(self):
        self.session.run(max_rounds=len(self.steps))
        compared = [line for line in self.hooks.logs
                    if line.startswith("作答对比：")]
        self.assertEqual(5, len(compared))
        for line in compared:
            self.assertTrue(line.endswith("，一致。"), line)

    def test_one_screencap_per_round(self):
        self.session.run(max_rounds=len(self.steps))
        self.assertEqual(len(self.steps), self.adb.screencaps)

    def test_question_limit_stops_run(self):
        session = Session(
            self.adb, run_config(question_limit=2), self.hooks,
            ocr=make_ocr(self.steps),
            answerer=make_answerer(self.manifest, self.steps),
            clock=self.clock.now, waiter=self.clock.advance)
        session._wait_and_submit = lambda timeout_s: True
        self.assertEqual(2, session.run(max_rounds=len(self.steps)))
        self.assertIn("达到「手动」本次上限 2 题", self.hooks.texts())


class GuardTest(unittest.TestCase):
    """边界：重复判分页、截图失败、未知页面、答案字母不存在、停止。"""

    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.steps = load_replay()
        cls.questions = [s for s in cls.steps if s["role"] == "question"]
        cls.results = [s for s in cls.steps if s["role"] == "result"]

    def build(self, steps, answerer=None, config=None):
        self.clock = FakeClock()
        self.adb = FakeAdb(load_frames(steps))
        self.hooks = RecordingHooks()
        self.session = Session(
            self.adb, config or run_config(), self.hooks,
            ocr=make_ocr(self.steps),
            answerer=answerer or make_answerer(self.manifest, self.steps),
            clock=self.clock.now, waiter=self.clock.advance)
        self.session._wait_and_submit = lambda timeout_s: True
        return self.session

    def test_repeated_result_page_counted_once(self):
        steps = [self.questions[0], self.results[0], self.results[0]]
        session = self.build(steps)
        self.assertEqual(1, session.run(max_rounds=len(steps)))
        self.assertIn("判定为未翻页", self.hooks.texts())

    def test_screencap_failure_skips_round(self):
        session = self.build(self.steps[:1])
        self.adb.fail_screencaps = 1
        self.assertFalse(session.run_once())
        self.assertIn("截图失败", self.hooks.texts())
        self.assertEqual([], self.adb.taps)

    def test_unknown_page_reported(self):
        session = self.build([self.questions[0]])
        session.vision.ocr = lambda frame: [([[0, 0], [10, 0], [10, 10], [0, 10]],
                                             "欢迎使用本系统")]
        self.assertFalse(session.run_once())
        self.assertIn("当前页面无法识别", self.hooks.texts())

    def test_answer_letter_missing_is_skipped(self):
        session = self.build(
            [self.questions[0], self.results[0]],
            answerer=lambda question, options, miss=0: "AD")
        self.assertEqual(1, session.run(max_rounds=2))
        self.assertIn("答案字母 D 未找到对应选项，跳过", self.hooks.texts())
        # 只有两个动作：点选项 A、点判分页的按钮；不存在的 D 没有可点的位置
        self.assertEqual(2, len(self.adb.taps))
        _, options = parse_question_page(self.questions[0]["ocr_lines"],
                                         self.manifest["frame_w"],
                                         self.manifest["frame_h"])
        pos = options["A"]["pos"]
        self.assertEqual((int(pos[0]), int(pos[1])), self.adb.taps[0])

    def test_stop_before_run_taps_nothing(self):
        session = self.build(self.steps)
        session.stop()
        self.assertEqual(0, session.run(max_rounds=3))
        self.assertEqual([], self.adb.taps)
        self.assertIn("收到停止请求", self.hooks.texts())

    def test_no_answer_skips_round_and_keeps_clicking_safe(self):
        session = self.build([self.questions[0]],
                             answerer=lambda question, options, miss=0: None)
        self.assertFalse(session.run_once())
        self.assertIn("未读取到有效答案", self.hooks.texts())
        self.assertEqual([], self.adb.taps)

    def test_failed_hook_does_not_break_round(self):
        class BrokenHooks(RecordingHooks):
            def on_stats(self, stats):
                raise RuntimeError("计数标签已销毁")

            def on_frame(self, frame, role):
                raise RuntimeError("预览画布已销毁")

        hooks = BrokenHooks()
        clock = FakeClock()
        adb = FakeAdb(load_frames(self.steps[:2]))
        session = Session(
            adb, run_config(), hooks, ocr=make_ocr(self.steps),
            answerer=make_answerer(self.manifest, self.steps),
            clock=clock.now, waiter=clock.advance)
        session._wait_and_submit = lambda timeout_s: True
        self.assertEqual(1, session.run(max_rounds=2))
        self.assertIn("on_frame", hooks.texts())
        self.assertIn("on_stats", hooks.texts())


if __name__ == "__main__":
    unittest.main()
