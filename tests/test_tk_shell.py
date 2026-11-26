# -*- coding: utf-8 -*-
"""Tk 适配器（V4 S4.5）：外壳现场 → Session，以及工作线程的收尾语义。

`ocr_app_tk` 顶层不 import Tk，所以这里可以完全离屏跑：假外壳只长出
`TkShell` 需要的那些字段，等价于把 OCRApp 的接口面缩到最小。
"""

import threading
import unittest
from unittest import mock

from app_state import RunConfig
from core.aibridge import AiAnswerSource
from core.app import RunWorkspace
from core.session import Session
from ocr_app_tk import TkHooks, TkShell


def run_config(**overrides):
    base = dict(prompt="请只回答案字母", ai_wait_ms=0, click_response_ms=0,
                step_ms=0, scroll_settle_ms=0, question_limit=5,
                save_records=False, save_shots=False, save_questions=False,
                auto_scroll=False)
    base.update(overrides)
    return RunConfig(**base)


class FakeApp:
    """模拟 OCRApp 的接口面（不建窗口）。"""

    def __init__(self):
        self.adb = mock.Mock()
        self.cfg = run_config()
        self.adb_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.ai_page_roi = (0, 0, 400, 900)
        self.ai_input_pos = (30, 40)
        self.ai_send_pos = (60, 70)
        self.scroll_pos = (10, 20)
        self.stats = {"answered": 0}
        self._workspace = None
        self._session = None
        self._last_state = None
        self.is_running = True
        self.logs = []
        self.bridge = mock.Mock()

    def log(self, message):
        self.logs.append(message)

    def _ai_bridge(self):
        return self.bridge

    def _wait_ocr_ready(self):
        return True


class TkHooksTest(unittest.TestCase):
    def test_callbacks_write_back_to_app(self):
        app = FakeApp()
        hooks = TkHooks(app)
        hooks.on_log("hi")
        hooks.on_stats({"answered": 3})
        hooks.on_state("result", "question")
        self.assertEqual(["hi"], app.logs)
        self.assertEqual({"answered": 3}, app.stats)
        self.assertEqual("result", app._last_state)

    def test_stats_is_a_snapshot(self):
        app = FakeApp()
        stats = {"answered": 1}
        TkHooks(app).on_stats(stats)
        stats["answered"] = 9
        self.assertEqual({"answered": 1}, app.stats)


class BuildSessionTest(unittest.TestCase):
    def test_wires_shell_fields(self):
        app = FakeApp()
        session = TkShell(app).build_session()
        self.assertIsInstance(session, Session)
        self.assertIsInstance(session.answerer, AiAnswerSource)
        self.assertIs(app.bridge, session.answerer.bridge)
        self.assertIs(app.cfg, session.cfg)
        self.assertIs(app.stop_event, session.stop_event)
        self.assertIs(app.adb_lock, session.device.lock)
        self.assertIsInstance(session.hooks, TkHooks)
        # 标定坐标在启动时快照进 answerer
        self.assertEqual((30, 40), session.answerer.input_pos)
        self.assertEqual((60, 70), session.answerer.send_pos)
        self.assertEqual((0, 0, 400, 900), session.answerer.roi)

    def test_workspace_attached(self):
        app = FakeApp()
        ws = RunWorkspace(run_dir="R", shot_dir="S")
        app._workspace = ws
        session = TkShell(app).build_session()
        self.assertEqual("R", session.run_dir)
        self.assertEqual("S", session.shot_dir)
        self.assertIs(ws, session._shot_saver.__self__)


class RunTest(unittest.TestCase):
    def test_run_hands_session_to_app_and_resets_flag(self):
        app = FakeApp()
        shell = TkShell(app)
        session = mock.Mock()
        shell.build_session = mock.Mock(return_value=session)
        shell.run()
        session.run.assert_called_once_with()
        self.assertIs(session, app._session)
        self.assertFalse(app.is_running)

    def test_run_logs_failure_and_still_resets_flag(self):
        app = FakeApp()
        shell = TkShell(app)
        shell.build_session = mock.Mock(side_effect=RuntimeError("boom"))
        shell.run()                       # 不向外抛
        self.assertFalse(app.is_running)
        self.assertTrue(any("任务异常终止" in m and "boom" in m
                            for m in app.logs))


if __name__ == "__main__":
    unittest.main()
