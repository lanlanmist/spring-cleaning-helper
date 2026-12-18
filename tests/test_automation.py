# -*- coding: utf-8 -*-
"""自动化模型（V4 S5.5）：标定流程、启动前置条件、线程收尾与停止。

`runner` 与 `ready` 是本模块专为测试留的注入口：不真的建 Session、不等
OCR，只测“点了启动会发生什么、什么时候才允许再启动”。真流程在
`tests/test_session_flow.py` 里已经用 FakeAdb 跑过。
"""

import os
import time
import unittest
from unittest import mock

# 与 test_capture 同理：整进程只能有一个 Qt 应用实例，且必须是 QGuiApplication
# （test_qt_pages / test_preview_item 建的就是它）。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication   # noqa: E402

from ui.automation_model import AutomationHooks, AutomationModel  # noqa: E402
from ui.capture import CaptureController         # noqa: E402
from app_state import (STATE_PAUSED_OFFLINE, STATE_QUESTION,   # noqa: E402
                       STATE_RECONNECTING)
from core import supermode as sm                   # noqa: E402
from core.answer.source import BrowserAnswerSource  # noqa: E402
from core.flow import SupermodeFlow                 # noqa: E402


class FakeSignal:
    """最小信号替身：只记住槽，`emit()` 时同步调用。

    槽可能是普通函数，也可能是另一个 Qt 信号（`Automation` 就是这么转发的
    「`params.supermodeChanged.connect(self.supermodeChanged)`」），后者要调
    它的 `.emit()` 而不是把它当函数。
    """

    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self):
        for slot in self.slots:
            relay = getattr(slot, "emit", None)
            if callable(relay):
                relay()
            else:
                slot()


class FakeParams:
    """ParamsModel 的属性面（自动化只读这几个）。"""

    def __init__(self, auto_scroll=False, ai_mode="window"):
        self.prompt = "只回字母"
        self.aiWait = 3000
        self.clickResponse = 800
        self.step = 150
        self.scrollSettle = 600
        self.questionLimit = 30
        self.reconnectTimeout = 10
        self.saveRecords = False
        self.saveResultScreens = False
        self.saveQuestionScreens = False
        self.autoScroll = auto_scroll
        self.aiMode = ai_mode
        # 超能模式段（S7.5）：`_supermode` 是模型的真身，其余是它的属性面
        self._supermode = {"steps": [{"find": "学习强行"},
                                     {"find": "我的任务"}]}
        self.supermodeEnabled = False
        self.supermodeUseCdp = False
        self.supermodePackage = "com.jnbank.jnsg"
        self.delayAuto = True
        self.questionLimitEnabled = True
        self.supermodeChanged = FakeSignal()

    def supermode_config(self):
        """`ParamsModel.supermode_config()` 的同名方法（S7.6 起启动时要快照）。

        真模型交出的也是**归一化后**的整段（缺键补全、坏值兜底），替身照办。
        """
        return sm.normalize_config(self._supermode)


class FakeAdb:
    serial = "S1"
    model_name = "HONOR V20"
    foreground = "com.jnbank.jnsg"

    def get_model(self):
        return self.model_name

    def foreground_package(self):
        return self.foreground


class FakeDevices:
    """DeviceModel 的属性面 + 共用的 adb 实例。"""

    def __init__(self, connected=True, adb=None):
        self.connected = connected
        self.serial = "S1"
        self._adb = adb if adb is not None else FakeAdb()

    def service(self):
        return self._adb


class FakeBrowser:
    """BrowserModel 的属性面：自动化只碰 ready / hidden_during_run / setHidden。"""

    def __init__(self, ready=True, hidden_during_run=True):
        self.ready = ready
        self.hidden = False
        self.calls = []
        self.siteName = "Kimi"
        self.status = "已载入：Kimi"
        self._want_hidden = hidden_during_run

    def hidden_during_run(self):
        return self._want_hidden

    def setHidden(self, flag):
        self.calls.append(bool(flag))
        self.hidden = bool(flag)


def wait_until(predicate, timeout=3.0):
    """转事件循环直到条件成立（信号跨线程排队，不转循环就等不到）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        QGuiApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    QGuiApplication.processEvents()
    return predicate()


class AutomationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def make(self, auto_scroll=False, connected=True, mode="window",
             browser=None):
        self.params = FakeParams(auto_scroll=auto_scroll, ai_mode=mode)
        self.logs = []
        self.capture = CaptureController(scale=1.0)
        self.model = AutomationModel(
            params=self.params, devices=FakeDevices(connected),
            capture=self.capture, log=self.logs.append, browser=browser)
        self.addCleanup(lambda: self.model.stopWith("测试收尾"))
        return self.model

    def calibrate_all(self, auto_scroll=False):
        """走完一遍一键标定（覆盖层不真开，直接提交结果）。"""
        model = self.model
        model.calibrateAll()
        model._capture.submitRegion(0, 0, 800, 600)
        model._capture.submitPoint(100, 200)
        model._capture.submitPoint(300, 400)
        if auto_scroll:
            model._capture.submitPoint(500, 600)

    # ------------------------------------------------------------------
    # 标定
    # ------------------------------------------------------------------
    def test_calibrate_all_walks_three_steps(self):
        model = self.make()
        model.calibrateAll()
        self.assertTrue(self.capture.is_open())
        self.assertFalse(self.capture.point_mode(), "第一步应是矩形框选")

        self.capture.submitRegion(0, 0, 800, 600)
        self.assertTrue(self.capture.is_open())
        self.assertTrue(self.capture.point_mode(), "第二步应是取点")

        self.capture.submitPoint(100, 200)
        self.assertTrue(self.capture.is_open())
        self.capture.submitPoint(300, 400)

        self.assertFalse(self.capture.is_open(), "三步走完应自己收起")
        self.assertTrue(model.calibrated)
        self.assertEqual((100, 200), model._input)
        self.assertEqual((300, 400), model._send)
        self.assertEqual(1, self.logs.count("标定完成：%s" % model.calibrationText))

    def test_calibrate_all_adds_scroll_when_auto_scroll(self):
        model = self.make(auto_scroll=True)
        model.calibrateAll()
        self.capture.submitRegion(0, 0, 800, 600)
        self.capture.submitPoint(100, 200)
        self.capture.submitPoint(300, 400)
        self.assertTrue(self.capture.is_open(), "勾了自动滚动应还有第四步")
        self.capture.submitPoint(500, 600)
        self.assertEqual((500, 600), model._scroll)
        self.assertTrue(model.calibrated)

    def test_single_step_calibration(self):
        """单独点某一项只走那一步，不牵动其他项。"""
        model = self.make()
        model.calibrateInput()
        self.assertTrue(self.capture.point_mode())
        self.capture.submitPoint(10, 20)
        self.assertFalse(self.capture.is_open())
        self.assertEqual((10, 20), model._input)
        self.assertIsNone(model._roi)
        self.assertFalse(model.calibrated)

    def test_cancel_clears_the_queue(self):
        model = self.make()
        model.calibrateAll()
        self.capture.submitRegion(0, 0, 800, 600)
        self.capture.cancel()          # 在“输入框”那步取消
        self.assertFalse(self.capture.is_open())
        self.assertEqual([], model._queue)
        self.assertIn("标定已取消。", self.logs)
        # 取消后不残留待办：再点“一键标定”应从页面区重新开始
        model.calibrateAll()
        self.assertFalse(self.capture.point_mode())

    # ------------------------------------------------------------------
    # 启动前置条件
    # ------------------------------------------------------------------
    def test_start_requires_device(self):
        model = self.make(connected=False)
        model.start()
        self.assertFalse(model.running)
        self.assertIn("请先连接 adb 设备。", self.logs)

    def test_start_requires_calibration(self):
        model = self.make()
        model.start()
        self.assertFalse(model.running)
        self.assertIn("请先完成“外部 AI 窗口标定”的三项内容。", self.logs)

    def test_start_requires_scroll_when_auto_scroll(self):
        model = self.make(auto_scroll=True)
        self.calibrate_all(auto_scroll=False)     # 只标了前三项
        model.start()
        self.assertFalse(model.running)
        self.assertIn("已勾选“自动滚动到页末”，请先设定滚动位置，或取消勾选。",
                      self.logs)

    # ------------------------------------------------------------------
    # 运行与停止
    # ------------------------------------------------------------------
    def test_start_and_finish_resets_running(self):
        model = self.make()
        self.calibrate_all()
        model._runner = lambda: None          # 线程立刻返回
        model.start()
        self.assertTrue(model.running)
        self.assertTrue(wait_until(lambda: not model.running),
                        "线程退出后 running 应复位")
        self.assertIn(">>> 自动化任务已启动。", self.logs)
        self.assertIn("任务已结束。", self.logs)

    def test_stop_releases_the_worker(self):
        model = self.make()
        self.calibrate_all()

        def runner():
            while not model._stop.wait(0.01):
                pass

        model._runner = runner
        model.start()
        self.assertTrue(model.running)
        model.stopWith("窗口内 Esc")
        self.assertIn("收到停止指令（窗口内 Esc），正在安全退出…", self.logs)
        self.assertTrue(wait_until(lambda: not model.running))

    def test_stop_with_source_names_the_entry(self):
        """停止日志写清入口（S21）：Esc / 按钮 / 全局，分不清就没法排查。

        2026-12-04 那次「只答了 10 题就结束」，日志只有一句“收到停止指令”，
        只能靠逐项排除才断定是 UI 层停的。
        """
        model = self.make()
        self.calibrate_all()

        def runner():
            while not model._stop.wait(0.01):
                pass

        model._runner = runner
        model.start()
        model.stopWith("紧急停止按钮")
        self.assertIn("收到停止指令（紧急停止按钮），正在安全退出…", self.logs)
        self.assertTrue(wait_until(lambda: not model.running))

    def test_stop_without_source_says_unknown(self):
        model = self.make()
        self.calibrate_all()

        def runner():
            while not model._stop.wait(0.01):
                pass

        model._runner = runner
        model.start()
        model.stopWith("")
        self.assertIn("收到停止指令（未知入口），正在安全退出…", self.logs)

    def test_fatal_stop_logs_then_stops_the_run(self):
        """发不出去这种“再试也没用”的错：记一条原因并立刻停机。

        少了这一步，同一题会按“读不到答案”被重发，直到撞上失败上限才停，
        界面上看就是“卡住”（用户 2026-11-27 报障）。
        """
        model = self.make()
        self.calibrate_all()
        model._runner = lambda: None
        model.start()

        model._fatal_stop("内置浏览器发不出题目，本次任务已停止。")

        self.assertTrue(model._stop.is_set())
        self.assertIn("内置浏览器发不出题目，本次任务已停止。", self.logs)

    def test_second_start_is_refused_while_worker_alive(self):
        """上一轮还没退出时不许起第二条：两个循环会同时操作设备。"""
        model = self.make()
        self.calibrate_all()
        gate = []

        def runner():
            while not model._stop.wait(0.01):
                pass

        model._runner = runner
        model.start()
        model.start()
        self.assertIn("上一轮任务尚未完全退出，请稍候再启动。", self.logs)
        gate.append(1)
        model.stopWith("测试")
        self.assertTrue(wait_until(lambda: not model.running))

    def test_running_counts_are_reported(self):
        """`on_stats` 从工作线程来，经信号回 GUI 线程改属性。"""
        model = self.make()
        self.calibrate_all()
        model._runner = lambda: model._statsRequested.emit(7)
        model.start()
        self.assertTrue(wait_until(lambda: model.answered == 7))

    # ------------------------------------------------------------------
    # 答案来源：内置浏览器（S6b-2）
    # ------------------------------------------------------------------
    def test_mode_reads_params(self):
        """模式以 params.aiMode 为准；认不出的值按内置浏览器算。"""
        model = self.make(mode="browser")
        self.assertEqual(model.mode, "browser")
        self.params.aiMode = "window"
        self.assertEqual(model.mode, "window")
        self.params.aiMode = "bogus"
        self.assertEqual(model.mode, "browser")

    def test_browser_mode_requires_ready_browser(self):
        model = self.make(mode="browser", browser=FakeBrowser(ready=False))
        model.start()
        self.assertFalse(model.running)
        self.assertIn("内置浏览器尚未就绪，请先到“AI 网页”页等页面载入完成。",
                      self.logs)

    def test_browser_mode_skips_calibration(self):
        """browser 模式不信标定：没标过也能起，只要浏览器就绪。"""
        model = self.make(mode="browser", browser=FakeBrowser())
        self.assertFalse(model.calibrated)
        model._runner = lambda: None
        model.start()
        self.assertTrue(model.running)
        self.assertTrue(wait_until(lambda: not model.running))
        self.assertIn(">>> 答案来源：内置浏览器", self.logs)

    def test_browser_hidden_during_run_and_restored(self):
        browser = FakeBrowser(hidden_during_run=True)
        model = self.make(mode="browser", browser=browser)
        model._runner = lambda: None
        model.start()
        self.assertTrue(browser.hidden, "启动后应藏起浏览器画面")
        self.assertTrue(wait_until(lambda: not model.running))
        self.assertEqual(browser.calls, [True, False], "结束后应恢复显示")
        self.assertFalse(browser.hidden)

    def test_browser_stays_visible_when_switch_off(self):
        browser = FakeBrowser(hidden_during_run=False)
        model = self.make(mode="browser", browser=browser)
        model._runner = lambda: None
        model.start()
        self.assertTrue(wait_until(lambda: not model.running))
        self.assertEqual(browser.calls, [])

    def test_window_mode_never_touches_browser(self):
        browser = FakeBrowser(hidden_during_run=True)
        model = self.make(mode="window", browser=browser)
        self.calibrate_all()
        model._runner = lambda: None
        model.start()
        self.assertTrue(wait_until(lambda: not model.running))
        self.assertEqual(browser.calls, [])

    def test_browser_mode_builds_browser_answer_source(self):
        browser = FakeBrowser()
        model = self.make(mode="browser", browser=browser)
        model._runner = lambda: None
        model.start()
        self.assertTrue(wait_until(lambda: not model.running))
        session = model._build_session()
        self.assertIsInstance(session.answerer, BrowserAnswerSource)
        self.assertIs(session.answerer.browser, browser)


    # ------------------------------------------------------------------
    # 超能模式（S7.5）
    # ------------------------------------------------------------------
    def test_supermode_text_and_hint_follow_params(self):
        """段住在 Params，Automation 只翻译：未启用/已启用两套文案。"""
        model = self.make(mode="browser", browser=FakeBrowser())
        self.assertFalse(model.supermodeEnabled)
        self.assertEqual(model.supermodeText, "超能模式未启用")
        self.assertIn("仅支持选择题", model.supermodeHint)
        self.assertNotIn("进入顺序", model.supermodeHint)

        self.params.supermodeEnabled = True
        self.params.supermodeUseCdp = True
        self.params.supermodeChanged.emit()
        self.assertTrue(model.supermodeEnabled)
        self.assertEqual(model.supermodeText, "已启用：2 步 · CDP")
        self.assertIn("学习强行 → 我的任务", model.supermodeHint)

    def test_supermode_signal_is_forwarded(self):
        model = self.make(mode="browser", browser=FakeBrowser())
        seen = []
        model.supermodeChanged.connect(lambda: seen.append(1))
        self.params.supermodeChanged.emit()
        self.assertEqual(seen, [1])

    def test_start_logs_supermode_when_enabled(self):
        model = self.make(mode="browser", browser=FakeBrowser())
        self.params.supermodeEnabled = True
        model._runner = lambda: None
        model.start()
        self.assertTrue(wait_until(lambda: not model.running))
        self.assertIn(">>> 超能模式已启用：2 步 · OCR", self.logs)

    def test_start_keeps_log_quiet_when_disabled(self):
        model = self.make(mode="browser", browser=FakeBrowser())
        model._runner = lambda: None
        model.start()
        self.assertTrue(wait_until(lambda: not model.running))
        self.assertFalse([line for line in self.logs if "超能模式" in line])

    # ------------------------------------------------------------------
    # 超能模式接线（S7.6）：快照带整段、编排与 Session 共用一个设备
    # ------------------------------------------------------------------
    def test_snapshot_carries_the_supermode_segment(self):
        model = self.make()
        self.params._supermode = {"enabled": True,
                                  "steps": [{"find": "学习强行"}],
                                  "max_refresh": 2}
        cfg = model._snapshot()
        self.assertTrue(cfg.supermode["enabled"])
        self.assertEqual(["学习强行"],
                         [entry["find"] for entry in cfg.supermode["steps"]])
        # 归一化会补全缺键：手写的 max_refresh 原样带过，包名回默认值
        self.assertEqual(2, cfg.supermode["max_refresh"])
        self.assertEqual(sm.DEFAULT_PACKAGE, cfg.supermode["package"])

    def test_snapshot_without_params_has_empty_segment(self):
        model = AutomationModel(log=lambda text: None)
        self.assertEqual({}, model._snapshot().supermode)

    def test_make_flow_shares_the_device_and_reads_steps(self):
        model = self.make()
        model._cfg = model._snapshot()
        device = mock.Mock()
        flow = model._make_flow(device)
        self.assertIsInstance(flow, SupermodeFlow)
        self.assertIs(device, flow.spine.device)
        self.assertEqual(("学习强行", "我的任务"), flow.steps)

    # ------------------------------------------------------------------
    # 断线自愈（S8）：参数快照带上限、状态胶囊带 (n)
    # ------------------------------------------------------------------
    def test_snapshot_carries_reconnect_timeout(self):
        model = self.make()
        self.params.reconnectTimeout = 7
        self.assertEqual(7, model._snapshot().reconnect_timeout_min)

    def test_state_text_shows_reconnect_attempts(self):
        model = self.make()
        hooks = AutomationHooks(model)
        hooks.on_state(STATE_RECONNECTING, STATE_PAUSED_OFFLINE)
        self.assertEqual("设备离线，正在重连", model.stateText)
        hooks.on_stats({"answered": 0, "reconnect": 3})
        self.assertEqual("设备离线，正在重连 (3)", model.stateText)
        # 恢复后回到答题页：不再带 (n)
        hooks.on_state(STATE_QUESTION, STATE_RECONNECTING)
        self.assertEqual("答题中", model.stateText)

    def test_offline_pause_has_its_own_label(self):
        model = self.make()
        AutomationHooks(model).on_state(STATE_PAUSED_OFFLINE, STATE_QUESTION)
        self.assertEqual("设备离线，已暂停", model.stateText)

    # ------------------------------------------------------------------
    # 前台包名（S10）：超能模式卡片上的「获取当前前台」
    # ------------------------------------------------------------------
    def test_detect_package_writes_the_segment(self):
        model = self.make()
        model.detectPackage()
        self.assertTrue(wait_until(
            lambda: model.packageProbeText == "已取到：com.jnbank.jnsg"))
        self.assertEqual("com.jnbank.jnsg", self.params.supermodePackage)
        self.assertIn("超能模式：前台包名已设为 com.jnbank.jnsg。", self.logs)

    def test_detect_package_needs_a_device(self):
        model = self.make(connected=False)
        model.detectPackage()
        self.assertEqual("请先连接设备", model.packageProbeText)

    def test_detect_package_reports_a_read_failure(self):
        model = self.make()
        self.params.supermodePackage = "cn.old"

        def boom():
            raise RuntimeError("adb 返回错误：error: no devices/emulators found")

        self.model._devices._adb.foreground_package = boom
        model.detectPackage()
        self.assertTrue(wait_until(
            lambda: model.packageProbeText.startswith("读取失败")))
        # 读失败不动已有包名：宁可留着上次的值，也不要抹成空
        self.assertEqual("cn.old", self.params.supermodePackage)
        self.assertTrue([line for line in self.logs if "读取前台包名失败" in line])


if __name__ == "__main__":
    unittest.main()
