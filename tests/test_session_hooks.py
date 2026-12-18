# -*- coding: utf-8 -*-
"""hooks 契约：空实现、取值集合与 emit 的容错。

emit 的容错是这一拍真正的交付物：S4 之后 Session 与 UI 之间只剩这四个
回调，一旦某个回调抛异常就整条自动化停摆，代价太大。所以“回调坏了只丢
一条通知，答题继续”必须在这里钉死。
"""

import unittest

from app_state import STATE_QUESTION, STATE_RESULT
from core.hooks import (FRAME_AI, FRAME_OTHER, FRAME_QUESTION, FRAME_RESULT,
                        FRAME_ROLES, NULL_HOOKS, SessionHooks, emit)


class SessionHooksDefaultTest(unittest.TestCase):

    def test_default_methods_are_noops(self):
        hooks = SessionHooks()
        self.assertIsNone(hooks.on_log("hello"))
        self.assertIsNone(hooks.on_stats({"answered": 0}))
        self.assertIsNone(hooks.on_frame(object(), FRAME_QUESTION))
        self.assertIsNone(hooks.on_state(STATE_RESULT, STATE_QUESTION))

    def test_null_hooks_is_session_hooks(self):
        self.assertIsInstance(NULL_HOOKS, SessionHooks)

    def test_frame_roles_align_with_states(self):
        self.assertEqual(STATE_QUESTION, FRAME_QUESTION)
        self.assertEqual(STATE_RESULT, FRAME_RESULT)
        self.assertEqual(4, len(set(FRAME_ROLES)))
        for role in (FRAME_QUESTION, FRAME_RESULT, FRAME_AI, FRAME_OTHER):
            self.assertIn(role, FRAME_ROLES)


class EmitTest(unittest.TestCase):

    def test_calls_callback_and_reports_success(self):
        seen = []
        hooks = SessionHooks()
        hooks.on_log = seen.append
        self.assertTrue(emit(hooks, "on_log", "一行日志"))
        self.assertEqual(["一行日志"], seen)

    def test_missing_callback_is_not_an_error(self):
        class Bare:
            pass

        self.assertFalse(emit(Bare(), "on_log", "x"))

    def test_exception_turns_into_one_log(self):
        class Recorder(SessionHooks):
            def __init__(self):
                self.logs = []

            def on_log(self, message):
                self.logs.append(message)

            def on_state(self, state, prev):
                raise ValueError("按钮不存在")

        hooks = Recorder()
        self.assertFalse(emit(hooks, "on_state", STATE_RESULT, None))
        self.assertEqual(1, len(hooks.logs))
        self.assertIn("on_state", hooks.logs[0])
        self.assertIn("按钮不存在", hooks.logs[0])

    def test_log_failure_does_not_recurse(self):
        class BadLog(SessionHooks):
            def __init__(self):
                self.calls = 0

            def on_log(self, message):
                self.calls += 1
                raise RuntimeError("日志区已销毁")

        hooks = BadLog()
        self.assertFalse(emit(hooks, "on_log", "x"))
        self.assertEqual(1, hooks.calls)

    def test_still_logs_after_stats_failure(self):
        """on_stats 坏掉之后，后续的 on_log 必须照常送达。"""
        class Recorder(SessionHooks):
            def __init__(self):
                self.logs = []

            def on_log(self, message):
                self.logs.append(message)

            def on_stats(self, stats):
                raise RuntimeError("计数标签已销毁")

        hooks = Recorder()
        emit(hooks, "on_stats", {"answered": 1})
        emit(hooks, "on_log", "继续答题")
        self.assertIn("继续答题", hooks.logs)


if __name__ == "__main__":
    unittest.main()
