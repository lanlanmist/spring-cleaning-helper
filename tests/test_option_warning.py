# -*- coding: utf-8 -*-
"""题面残缺提醒：四个选项渲染成同一段文本时，日志里要留一句。

S4.4 起这两条提示随答题流程搬进 `core.session.Session`；这里用不启动线程
的 Session（adb 为空）直接跑，断言口径与 V3.4 一致。
"""

import unittest

from app_state import RunConfig
from core.session import Session
from tests.fakes import RecordingHooks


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


def opts(*texts):
    return {chr(ord("A") + i): {"text": t, "pos": (540, 800 + i * 160)}
            for i, t in enumerate(texts)}


class DegenerateOptionsTest(unittest.TestCase):
    def test_all_same_warns(self):
        """q015：四个选项都只剩 `txt`。"""
        session, hooks = make_session()
        session._note_option_texts(opts("txt", "txt", "‘txt", "txt"))
        self.assertTrue(any("选项文本全部相同" in m for m in hooks.logs),
                        hooks.logs)
        # 全部相同时只说一句，不再额外报“部分重复”
        self.assertFalse(any("选项文本重复" in m for m in hooks.logs),
                         hooks.logs)

    def test_partial_dup_warns(self):
        """真机 11-26 q008：A 与 B 渲染后都是 `length是2`，只有这一对重复。"""
        session, hooks = make_session()
        session._note_option_texts(opts("length是2", "length是2",
                                        "length是1", "arr[0][1]是2"))
        text = "\n".join(hooks.logs)
        self.assertIn("选项文本重复", text)
        self.assertIn("A/B 都是“length是2”", text)
        self.assertNotIn("选项文本全部相同", text)

    def test_single_dup_pair_ignores_empty(self):
        """未识别到文本的空选项不参与比对（否则空串会被当成一对）。"""
        session, hooks = make_session()
        session._note_option_texts(opts("尾", "", "头", ""))
        self.assertEqual([], hooks.logs)

    def test_distinct_silent(self):
        session, hooks = make_session()
        session._note_option_texts(opts("tail", "head", "cat", "less"))
        self.assertEqual([], hooks.logs)

    def test_single_option_silent(self):
        """只剩一个选项（长题滚动中途）不算“全部相同”。"""
        session, hooks = make_session()
        session._note_option_texts(opts("tail"))
        self.assertEqual([], hooks.logs)

    def test_empty_texts_ignored(self):
        session, hooks = make_session()
        session._note_option_texts(opts("", ""))
        self.assertEqual([], hooks.logs)


class SameRowTest(unittest.TestCase):
    """坐标重合：真机 1125 第四轮 Q1，A/B 同在 y=752、C/D 同在 y=1450。"""

    def test_overlapping_rows_warn(self):
        session, hooks = make_session()
        session._note_option_rows({
            "A": {"text": "x", "pos": (540, 753)},
            "B": {"text": "y", "pos": (540, 752)},
            "C": {"text": "z", "pos": (540, 1450)},
            "D": {"text": "w", "pos": (540, 1451)}})
        self.assertEqual(2, sum("几乎重合" in m for m in hooks.logs), hooks.logs)

    def test_distinct_rows_silent(self):
        session, hooks = make_session()
        session._note_option_rows({
            "A": {"text": "x", "pos": (540, 753)},
            "B": {"text": "y", "pos": (540, 984)},
            "C": {"text": "z", "pos": (540, 1217)},
            "D": {"text": "w", "pos": (540, 1451)}})
        self.assertEqual([], hooks.logs)

    def test_second_tap_on_same_row_skipped(self):
        session, hooks = make_session()
        tapped = {"A": (540, 753)}
        self.assertTrue(session._same_row_tapped("B", (540, 752), tapped))
        self.assertIn("跳过以免反选", hooks.logs[0])

    def test_far_row_not_skipped(self):
        session, hooks = make_session()
        self.assertFalse(session._same_row_tapped("B", (540, 984),
                                                 {"A": (540, 753)}))
        self.assertEqual([], hooks.logs)


if __name__ == "__main__":
    unittest.main()
