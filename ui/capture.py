# -*- coding: utf-8 -*-
"""全屏框选器（V4 S5.5）：替代 Tk 时代的 `gui_selectors`。

Tk 版靠一个 alpha=0.3 的全屏 Toplevel + Canvas 拖拽；Qt 版把"画"交给
`ui/qml/CaptureOverlay.qml`，本模块只做三件事：

1. **开与关**：把提示语与模式写进覆盖层，显示/隐藏那个顶层窗口；
2. **坐标换算**：QML 报上来的是逻辑像素（高 DPI 下 1 逻辑像素 = 1.25 物理
   像素），而 `core.aibridge` 的鼠标点击（pyautogui）与截屏（mss）都要**物理
   像素**——这里乘 `devicePixelRatio`，并归一成左上/右下两个角；
3. **结果广播**：`regionPicked` / `pointPicked` / `cancelled`。

结果不落盘（与 Tk 版一致：标定只在运行期有效），存哪一项由
`ui/automation_model.py` 决定——它知道当前在标"页面区"还是"发送键"。
"""

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QGuiApplication

# 拖出来比这还小的框按误触处理（物理像素）：Tk 版没这一层，点到一下就
# 用 0 宽的区域去截图，后面 AI 读答案会一直读空。
MIN_SPAN = 8
# 覆盖层不透明度：与 Tk 的 attributes("-alpha", 0.3) 同量级，
# 再高就看不清底下的 AI 窗口，再低提示条快看不清了
OPACITY = 0.4


class CaptureController(QObject):
    """覆盖层的 Python 侧把手：打开 → 收坐标 → 关闭。"""

    regionPicked = Signal(object)   # (x1, y1, x2, y2)，物理像素，左上→右下
    pointPicked = Signal(object)    # (x, y)，物理像素
    cancelled = Signal()            # Esc 取消 / 框太小
    note = Signal(str)              # 给自动化转日志的一句话

    def __init__(self, overlay=None, scale=None, parent=None):
        super().__init__(parent)
        self._overlay = overlay
        self._scale = scale          # 测试注入；None = 问窗口要 devicePixelRatio
        self._open = False
        self._point_mode = False
        self._hint = ""

    # ------------------------------------------------------------------
    # 状态（测试与自动化都要看）
    # ------------------------------------------------------------------
    def is_open(self):
        return self._open

    def hint(self):
        return self._hint

    def point_mode(self):
        return self._point_mode

    def attach(self, overlay):
        """载入 Main.qml 之后把覆盖层交给本对象（测试可以不 attach）。"""
        self._overlay = overlay

    # ------------------------------------------------------------------
    # 开与关
    # ------------------------------------------------------------------
    @Slot(str)
    def beginRegion(self, hint):
        """打开矩形框选；结果走 `regionPicked`。"""
        self._begin(False, hint)

    @Slot(str)
    def beginPoint(self, hint):
        """打开取点；结果走 `pointPicked`。"""
        self._begin(True, hint)

    def _begin(self, point_mode, hint):
        self._open = True
        self._point_mode = bool(point_mode)
        self._hint = "" if hint is None else str(hint)
        overlay = self._overlay
        if overlay is None:          # 没有 QML（单测）：只记状态
            return
        overlay.setProperty("hint", self._hint)
        overlay.setProperty("pointMode", self._point_mode)
        self._fit_screen(overlay)
        overlay.setOpacity(OPACITY)
        overlay.setVisible(True)
        overlay.requestActivate()    # Esc 要在覆盖层里生效，得先拿到焦点

    def _fit_screen(self, overlay):
        """把覆盖层铺满所在屏幕（逻辑坐标，与 QML 鼠标坐标同一量纲）。"""
        screen = overlay.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            overlay.setGeometry(screen.geometry())

    @Slot()
    def close(self):
        """收起覆盖层（提交与取消都要走这里）。"""
        self._open = False
        overlay = self._overlay
        if overlay is not None:
            overlay.setVisible(False)

    # ------------------------------------------------------------------
    # QML 回调（逻辑像素进，物理像素出）
    # ------------------------------------------------------------------
    @Slot(float, float, float, float)
    def submitRegion(self, x1, y1, x2, y2):
        if not self._open:
            return                   # 迟到的一帧（窗口已关）：别覆盖新结果
        self.close()
        left, right = sorted((self.to_x(x1), self.to_x(x2)))
        top, bottom = sorted((self.to_y(y1), self.to_y(y2)))
        if right - left < MIN_SPAN or bottom - top < MIN_SPAN:
            self.note.emit("框选区域太小，已忽略。")
            self.cancelled.emit()
            return
        self.regionPicked.emit((left, top, right, bottom))

    @Slot(float, float)
    def submitPoint(self, x, y):
        if not self._open:
            return
        self.close()
        self.pointPicked.emit((self.to_x(x), self.to_y(y)))

    @Slot()
    def cancel(self):
        if not self._open:
            return
        self.close()
        self.cancelled.emit()

    # ------------------------------------------------------------------
    # 坐标换算
    # ------------------------------------------------------------------
    def to_x(self, value):
        return int(round(float(value) * self._dpr()))

    def to_y(self, value):
        return int(round(float(value) * self._dpr()))

    def _dpr(self):
        if self._scale is not None:
            return float(self._scale)
        overlay = self._overlay
        if overlay is not None:
            screen = overlay.screen()
            if screen is not None:
                return float(screen.devicePixelRatio())
        return 1.0
