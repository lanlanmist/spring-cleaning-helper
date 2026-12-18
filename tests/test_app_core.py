# -*- coding: utf-8 -*-
"""一次运行的组装与文件现场（V4 S4.5）。

`core.app` 承接了原先散在 Tk 外壳里的三件事：按开关建任务目录、决定截图
存哪、把现场装成 Session。这里全部离屏验证，不碰 Tk、不碰设备。
"""

import os
import re
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from app_state import RunConfig
from core.app import RunWorkspace, build_session
from core.cdp import Cdp
from core.exporter import SessionExporter
from core.hooks import SessionHooks


def run_config(**overrides):
    base = dict(prompt="请只回答案字母", ai_wait_ms=0, click_response_ms=0,
                step_ms=0, scroll_settle_ms=0, question_limit=5,
                save_records=False, save_shots=False, save_questions=False,
                auto_scroll=False)
    base.update(overrides)
    return RunConfig(**base)


class FakeAdb:
    """Session/Device 只读属性，不会真的执行命令。"""


class WorkspaceOpenTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ws_")
        self.logs = []

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def open(self, **flags):
        return RunWorkspace.open(self.root, run_config(**flags),
                                 self.logs.append)

    def test_all_off_creates_nothing(self):
        ws = self.open()
        self.assertIsNone(ws.run_dir)
        self.assertIsNone(ws.shot_dir)
        self.assertIsNone(ws.exporter)
        self.assertEqual([], os.listdir(self.root))
        self.assertEqual([], self.logs)

    def test_run_dir_named_by_start_time(self):
        ws = self.open(save_records=True)
        name = os.path.basename(ws.run_dir)
        self.assertTrue(re.fullmatch(r"\d{8}_\d{6}", name), name)
        self.assertTrue(os.path.isdir(ws.run_dir))
        # 任务目录建在传入的根目录下（生产里是 screenshots/）
        self.assertEqual(self.root, os.path.dirname(ws.run_dir))

    def test_records_only(self):
        ws = self.open(save_records=True)
        self.assertIsInstance(ws.exporter, SessionExporter)
        self.assertIsNone(ws.shot_dir)
        self.assertTrue(any("题目与答案将保存到" in m for m in self.logs))
        self.assertFalse(any("截图将保存到" in m for m in self.logs))

    def test_shots_only(self):
        ws = self.open(save_shots=True)
        self.assertIsNone(ws.exporter)
        self.assertEqual(os.path.join(ws.run_dir, "截图"), ws.shot_dir)
        self.assertTrue(os.path.isdir(ws.shot_dir))
        self.assertTrue(any("判分截图将保存到" in m for m in self.logs))
        self.assertFalse(any("题目截图将保存到" in m for m in self.logs))

    def test_questions_only(self):
        ws = self.open(save_questions=True)
        self.assertTrue(os.path.isdir(ws.shot_dir))
        self.assertTrue(any("题目截图将保存到" in m for m in self.logs))
        self.assertTrue(any("ai 开头" in m for m in self.logs))
        self.assertFalse(any("判分截图将保存到" in m for m in self.logs))

    def test_records_logged_before_shots(self):
        self.open(save_records=True, save_shots=True, save_questions=True)
        marks = [i for i, m in enumerate(self.logs)
                 if "题目与答案将保存到" in m or "判分截图将保存到" in m]
        self.assertEqual(2, len(marks))
        self.assertLess(marks[0], marks[1])

    def test_run_dir_failure_degrades_quietly(self):
        blocker = os.path.join(self.root, "occupied")
        with open(blocker, "w", encoding="utf-8") as f:
            f.write("x")
        ws = RunWorkspace.open(blocker, run_config(save_records=True,
                                                   save_shots=True),
                               self.logs.append)
        self.assertIsNone(ws.run_dir)
        self.assertIsNone(ws.exporter)
        self.assertIsNone(ws.shot_dir)
        self.assertTrue(any("任务目录创建失败" in m for m in self.logs))

    def test_shot_dir_failure_keeps_exporter(self):
        with mock.patch("core.app.os.makedirs",
                        side_effect=[None, OSError("denied")]) as makedirs:
            ws = RunWorkspace.open(self.root, run_config(save_records=True,
                                                         save_shots=True),
                                   self.logs.append)
        self.assertEqual(2, makedirs.call_count)
        self.assertIsNotNone(ws.exporter)
        self.assertIsNone(ws.shot_dir)
        self.assertTrue(any("截图目录创建失败，已禁用截图" in m for m in self.logs))


class BuildSessionTest(unittest.TestCase):
    def setUp(self):
        self.adb = FakeAdb()
        self.cfg = run_config()
        self.hooks = SessionHooks()

    def test_workspace_wires_three_fields(self):
        exporter = mock.Mock()
        ws = RunWorkspace(run_dir="R", shot_dir="S", exporter=exporter)
        session = build_session(self.adb, self.cfg, self.hooks,
                                answerer=None, workspace=ws)
        self.assertIs(exporter, session.exporter)
        self.assertEqual("R", session.run_dir)
        self.assertEqual("S", session.shot_dir)
        # shot_saver 就是 workspace.save_shot（bound method 每次新建，比 __self__）
        self.assertIs(ws, session._shot_saver.__self__)
        self.assertIs(RunWorkspace.save_shot, session._shot_saver.__func__)

    def test_without_workspace_records_nothing(self):
        session = build_session(self.adb, self.cfg, self.hooks, answerer=None)
        self.assertIsNone(session.exporter)
        self.assertIsNone(session._shot_saver)
        self.assertIsNone(session.run_dir)
        self.assertIsNone(session.shot_dir)

    def test_default_device_shares_hooks_and_lock(self):
        lock = threading.Lock()
        session = build_session(self.adb, self.cfg, self.hooks,
                                answerer=None, lock=lock)
        self.assertIs(self.hooks, session.device.hooks)
        self.assertIs(lock, session.device.lock)

    def test_injected_device_is_kept(self):
        device = mock.Mock()
        session = build_session(self.adb, self.cfg, self.hooks,
                                answerer=None, device=device)
        self.assertIs(device, session.device)

    def test_stop_event_shared_with_shell(self):
        event = threading.Event()
        session = build_session(self.adb, self.cfg, self.hooks,
                                answerer=None, stop_event=event)
        self.assertIs(event, session.stop_event)

    def test_explicit_shot_saver_wins(self):
        saver = mock.Mock()
        ws = RunWorkspace(shot_dir="S")
        session = build_session(self.adb, self.cfg, self.hooks,
                                answerer=None, workspace=ws,
                                shot_saver=saver)
        self.assertIs(saver, session._shot_saver)

    def test_flow_factory_gets_the_shared_device(self):
        """超能模式：编排与答题必须用同一个设备（同一台手机的同一个串口）。"""
        seen = {}
        flow = mock.Mock()

        def factory(device):
            seen["device"] = device
            return flow

        device = mock.Mock()
        session = build_session(self.adb, self.cfg, self.hooks,
                                answerer=None, device=device,
                                flow_factory=factory)
        self.assertIs(device, seen["device"])
        self.assertIs(device, session.device)
        self.assertIs(flow, session.flow)

    def test_without_flow_factory_stays_classic(self):
        session = build_session(self.adb, self.cfg, self.hooks, answerer=None)
        self.assertIsNone(session.flow)
        self.assertIsNone(session._pending)

    def test_cdp_built_when_data_source_is_cdp(self):
        """S7.8：取题通道选 CDP 时由这里造 Cdp（连不连得上留给 Session 回退）。"""
        cfg = run_config(supermode={"data_source": "cdp", "steps": []})
        session = build_session(self.adb, cfg, self.hooks, answerer=None)
        self.assertIsInstance(session.cdp, Cdp)
        self.assertIs(self.adb, session.cdp.adb)
        self.assertIs(self.hooks, session.cdp.hooks)

    def test_cdp_absent_for_other_data_sources(self):
        cases = [
            ("没启用超能模式", run_config()),
            ("OCR 通道", run_config(supermode={"data_source": "ocr"})),
        ]
        for name, cfg in cases:
            with self.subTest(name=name):
                session = build_session(self.adb, cfg, self.hooks,
                                        answerer=None)
                self.assertIsNone(session.cdp)

    def test_explicit_cdp_wins(self):
        """诊断脚本与测试要能注入桩，别被参数快照覆盖掉。"""
        cdp = mock.Mock()
        cfg = run_config(supermode={"data_source": "cdp"})
        session = build_session(self.adb, cfg, self.hooks,
                                answerer=None, cdp=cdp)
        self.assertIs(cdp, session.cdp)


if __name__ == "__main__":
    unittest.main()
