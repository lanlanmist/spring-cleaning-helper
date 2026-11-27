# -*- coding: utf-8 -*-
"""全屏框选器（V4 S5.5）：坐标换算、归一、误触与取消。

为什么单测：框选结果直接喂给 pyautogui / mss，高 DPI 屏上少乘一次
`devicePixelRatio` 就会整体偏到屏幕右下角——而这在 100% 缩放的开发机上
看不出来。这里把换算钉死，真机只验"能不能框到"。
"""

import os
import unittest

# 整个测试进程只允许存在一个 Qt 应用实例，且必须与 test_qt_pages /
# test_preview_item 的 QGuiApplication 同型：先建个 QCoreApplication 占位，
# 后面再建 QGuiApplication 会直接让进程崩掉（0xC0000409）。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication   # noqa: E402

import ui.capture as capture                # noqa: E402


class FakeScreen:
    """`QScreen` 的替身：只提供 geometry()。"""

    def geometry(self):
        return "SCREEN"


class FakeOverlay:
    """覆盖层窗口的替身：记录 Python 写进去的每个动作。"""

    def __init__(self):
        self.props = {}
        self.visible = False
        self.activated = False
        self.geometry = None
        self.opacity = 1.0

    def setProperty(self, name, value):
        self.props[name] = value

    def setVisible(self, flag):
        self.visible = bool(flag)

    def setOpacity(self, value):
        self.opacity = float(value)

    def requestActivate(self):
        self.activated = True

    def setGeometry(self, geo):
        self.geometry = geo

    def screen(self):
        return FakeScreen()


class CaptureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def make(self, scale=1.0, overlay=None):
        ctrl = capture.CaptureController(overlay=overlay, scale=scale)
        self.events = []
        ctrl.regionPicked.connect(lambda rect: self.events.append(("region", rect)))
        ctrl.pointPicked.connect(lambda pos: self.events.append(("point", pos)))
        ctrl.cancelled.connect(lambda: self.events.append(("cancel", None)))
        ctrl.note.connect(lambda text: self.events.append(("note", text)))
        return ctrl

    # ------------------------------------------------------------------
    # 坐标
    # ------------------------------------------------------------------
    def test_region_is_scaled_to_physical_pixels(self):
        """逻辑像素 × devicePixelRatio = 物理像素（高分屏 150%）。"""
        ctrl = self.make(scale=1.5)
        ctrl.beginRegion("AI 页面")
        ctrl.submitRegion(10, 20, 110, 220)
        self.assertEqual([("region", (15, 30, 165, 330))], self.events)

    def test_region_normalises_reverse_drag(self):
        """从右下往左上拖：结果仍是左上→右下，不能出现负宽高。"""
        ctrl = self.make(scale=1.5)
        ctrl.beginRegion("AI 页面")
        ctrl.submitRegion(200, 300, 100, 150)
        self.assertEqual([("region", (150, 225, 300, 450))], self.events)

    def test_point_is_scaled(self):
        ctrl = self.make(scale=1.25)
        ctrl.beginPoint("输入框")
        ctrl.submitPoint(100, 200)
        self.assertEqual([("point", (125, 250))], self.events)

    # ------------------------------------------------------------------
    # 误触与迟到
    # ------------------------------------------------------------------
    def test_tiny_region_is_treated_as_cancel(self):
        """点到一下就松开不该产生 0 宽区域（后面 AI 读答案会一直读空）。"""
        ctrl = self.make()
        ctrl.beginRegion("AI 页面")
        ctrl.submitRegion(10, 10, 12, 12)
        kinds = [kind for kind, _ in self.events]
        self.assertEqual(["note", "cancel"], kinds)

    def test_submit_after_close_is_ignored(self):
        """窗口已经关掉后迟到的一帧不能覆盖新结果。"""
        ctrl = self.make()
        ctrl.beginPoint("输入框")
        ctrl.cancel()
        ctrl.submitPoint(50, 60)
        self.assertEqual([("cancel", None)], self.events)

    def test_cancel_only_fires_once(self):
        ctrl = self.make()
        ctrl.beginPoint("发送键")
        ctrl.cancel()
        ctrl.cancel()
        self.assertEqual([("cancel", None)], self.events)

    # ------------------------------------------------------------------
    # 覆盖层
    # ------------------------------------------------------------------
    def test_begin_and_close_drive_the_overlay(self):
        overlay = FakeOverlay()
        ctrl = self.make(overlay=overlay)
        ctrl.beginPoint("点击外部 AI 的发送键")
        self.assertEqual("点击外部 AI 的发送键", overlay.props["hint"])
        self.assertTrue(overlay.props["pointMode"])
        self.assertTrue(overlay.visible)
        self.assertTrue(overlay.activated, "覆盖层没拿到焦点，Esc 就取消不了")
        self.assertEqual("SCREEN", overlay.geometry, "覆盖层没铺满屏幕")
        self.assertLess(overlay.opacity, 1.0, "覆盖层应是半透明的")

        ctrl.cancel()
        self.assertFalse(overlay.visible)
        self.assertFalse(ctrl.is_open())

    def test_region_mode_flag(self):
        overlay = FakeOverlay()
        ctrl = self.make(overlay=overlay)
        ctrl.beginRegion("框选 AI 页面")
        self.assertFalse(overlay.props["pointMode"])


if __name__ == "__main__":
    unittest.main()
