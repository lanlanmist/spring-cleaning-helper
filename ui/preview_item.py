# -*- coding: utf-8 -*-
"""预览画布（V4 S5.3）：一帧手机画面 + 调试叠加层。

两件事必须做对：

1. numpy → QImage **不转 PIL**。帧本来就是 RGB 连续内存，QImage 引用一段
   字节再 copy() 一份就够了；走 PIL 要多一次全图编码/解码（1080×2400 约
   7.8MB），30fps 下等于白扔几毫秒。非连续数组（切片、转置）必须先
   `ascontiguousarray`，否则 QImage 按行跨度读出来是斜的。
2. 叠加层不另写一套几何。坐标、线宽、半径、虚线分段全部来自
   `core.overlay` 的纯函数——PIL 留档（tools/replay.py）与 QPainter 预览
   画的是同一份数据，这正是 S4 把 overlay 做成"只做几何"的初衷，S5.3 只是
   补上第二条渲染路径。

坐标口径：叠加层一律用**原图像素**画，靠 `QPainter.scale` 缩到控件尺寸；
这样线宽 2px、点击半径 18px 这些常量与 PIL 版同义，不会出现"缩小后线粗了"
或"换分辨率就变细"。只有文字用屏幕像素（固定 10px），因为原图 12px 的字
缩到 240 宽的预览里只剩 3px，等于没画。

线程约定：`setFrame()` 允许在工作线程调（`hooks.on_frame` 就在那种线程）。
帧先变成 QImage（已脱离 numpy 内存），再用 queued 信号排队回 GUI 线程，
QQuickItem 永远只在 GUI 线程被摸。
"""

import numpy as np
from PySide6.QtCore import Property, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from PySide6.QtQuick import QQuickPaintedItem

from core import overlay

# 叠加层文字在**屏幕**上的字号（原图坐标系里只有 3px，读不出来）
LABEL_FONT_PX = 10

# 像素对齐没有统一偏移量（S5.3 实测，别再试）：
# 给 2px 笔整体补 1 格，整数坐标的槽位线 IoU 从 0.32 升到 0.95，但真实数据
# 里的点击点是浮点坐标（如 1241.5），同一补偿把它从 0.81 拉到 0.33——
# PIL 与 QPainter 对浮点坐标的取整规则本就不同，没有一组常量能两头兼顾。
# 真实数据优先，所以不补；残留差异在 240px 宽的预览里远小于 1 个屏幕像素。
# 两处确定正确的对齐保留：矩形用闭区间（PIL 含右/下边）、线条用方头。


def qimage_from_rgb(frame):
    """numpy 帧 → QImage 深拷贝（不经过 PIL）。

    按 `hooks.on_frame` 的契约帧是 RGB `(h, w, 3)`；顺手兼容灰度与 RGBA。
    QImage 不持有 numpy 的内存，必须 copy()，否则调用方复用了 buffer（
    adb 每帧新分配，但调用方也可能复用）时画面会变花。
    """
    arr = np.asarray(frame)
    if arr.ndim == 2:
        arr = np.repeat(arr[:, :, None], 3, axis=2)
    if arr.ndim != 3 or arr.shape[2] not in (1, 3, 4):
        raise ValueError("帧必须是 (h, w, 3) 的 RGB 数组，实际 %r"
                         % (arr.shape,))
    if arr.shape[2] == 1:
        arr = np.repeat(arr, 3, axis=2)
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    fmt = (QImage.Format_RGBA8888 if arr.shape[2] == 4
           else QImage.Format_RGB888)
    # bytes() 走一次显式拷贝，之后 QImage 与 numpy 彻底脱钩
    return QImage(bytes(arr.data), w, h, arr.strides[0], fmt).copy()


def fit_rect(rect, img_w, img_h):
    """把 img_w×img_h 等比放进 rect 并居中，返回 (QRectF, scale)。"""
    rect = QRectF(rect)
    if img_w <= 0 or img_h <= 0:
        return rect, 1.0
    scale = min(rect.width() / img_w, rect.height() / img_h)
    w, h = img_w * scale, img_h * scale
    x = rect.x() + (rect.width() - w) / 2.0
    y = rect.y() + (rect.height() - h) / 2.0
    return QRectF(x, y, w, h), scale


class PreviewItem(QQuickPaintedItem):
    """QML 里的预览画布：`setFrame(帧, debug, role)` 就换一屏。

    QML 侧只读 `hasFrame` / `frameSize` / `role` 三个属性做说明文字，真正
    的画面与叠加层都在 `paint()` 里画。
    """

    # 从工作线程把 (QImage, debug, role) 排队回 GUI 线程
    frameReady = Signal(object, object, str)
    # 三个只读属性共用一条通知
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image = None
        self._debug = {}
        self._role = ""
        self._frame_w = 0
        self._frame_h = 0
        # 抗锯齿跟随 QQuickPaintedItem 的 antialiasing 属性（默认开）：
        # 开关必须归一处——缩到 240px 宽时 1px 的 OCR 框不开抗锯齿会断成虚线，
        # 而做"与 PIL 版逐像素对比"时要临时关掉它，两条需求只能靠一个开关切。
        self.setAntialiasing(True)
        self.setRenderTarget(QQuickPaintedItem.Image)
        self.frameReady.connect(self._apply_frame, Qt.QueuedConnection)

    # ------------------------------------------------------------------
    # 数据入口
    # ------------------------------------------------------------------
    def setFrame(self, frame, debug=None, role=""):
        """喂一帧（任意线程）。`debug` 结构见 core.overlay 的模块注释。"""
        self.frameReady.emit(qimage_from_rgb(frame), dict(debug or {}),
                             str(role))

    def setImage(self, image, debug=None, role=""):
        """已经转好 QImage 的入口（S5.4 之后 Session 侧可复用同一张图）。"""
        self.frameReady.emit(image, dict(debug or {}), str(role))

    def clear(self):
        """回到"没有画面"状态（断开设备时用）。"""
        self.frameReady.emit(None, {}, "")

    def _apply_frame(self, image, debug, role):
        """GUI 线程：落数据 + 请求重绘。"""
        self._image = image if (image is not None and not image.isNull()) else None
        self._debug = debug or {}
        self._role = role
        if self._image is not None:
            self._frame_w = self._image.width()
            self._frame_h = self._image.height()
        self.changed.emit()
        self.update()

    # ------------------------------------------------------------------
    # 给 QML 的只读属性
    # ------------------------------------------------------------------
    def _get_has_frame(self):
        return self._image is not None

    def _get_frame_size(self):
        if self._image is None:
            return ""
        return "%dx%d" % (self._frame_w, self._frame_h)

    def _get_role(self):
        return self._role

    hasFrame = Property(bool, _get_has_frame, notify=changed)
    frameSize = Property(str, _get_frame_size, notify=changed)
    role = Property(str, _get_role, notify=changed)

    # ------------------------------------------------------------------
    # 绘制
    # ------------------------------------------------------------------
    def paint(self, painter):
        self.paint_over(painter, QRectF(0, 0, self.width(), self.height()))

    def paint_over(self, painter, rect):
        """把帧等比铺进 rect 并叠加调试层；没有帧就什么都不画。"""
        if self._image is None:
            return
        target, scale = fit_rect(rect, self._image.width(),
                                 self._image.height())
        painter.save()
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.drawImage(target, self._image)
        painter.restore()
        if self._debug:
            self._paint_debug(painter, target, scale)

    def _paint_debug(self, painter, target, scale):
        debug = self._debug
        width, thin = overlay.line_widths()          # 原图像素：2 / 1
        ox, oy = target.x(), target.y()
        band = overlay.band_box(debug)

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, bool(self.antialiasing()))
        # 之后一律用原图像素坐标，靠这两行缩到控件上
        painter.translate(ox, oy)
        painter.scale(scale, scale)

        # 竖带淡填充：PIL 的矩形是闭区间（含右/下边），Qt 是半开，宽高各补 1
        if band:
            x0, y0, x1, y1 = band
            painter.fillRect(QRectF(x0, y0, x1 - x0 + 1, y1 - y0 + 1),
                             QColor(*(overlay.COLOR_BAND
                                      + (overlay.BAND_FILL_ALPHA,))))
            painter.setPen(_pen(overlay.COLOR_BAND, width))
            corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
            for i in range(4):
                for seg in overlay.dashed_segments(corners[i],
                                                   corners[(i + 1) % 4]):
                    painter.drawLine(QPointF(seg[0], seg[1]),
                                     QPointF(seg[2], seg[3]))

        painter.setPen(_pen(overlay.COLOR_OCR, thin))
        for pts in overlay.ocr_polylines(debug):
            poly = [QPointF(x, y) for x, y in pts]
            poly.append(poly[0])
            painter.drawPolyline(poly)

        painter.setPen(_pen(overlay.COLOR_SLOT, width))
        for _, x0, x1, y in overlay.slot_rows(debug, self._frame_w or 1):
            painter.drawLine(QPointF(x0, y), QPointF(x1, y))

        marker = overlay.click_marker(debug)
        if marker:
            cx, cy, r, arm = marker
            painter.setPen(_pen(overlay.COLOR_CLICK, width))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), r, r)
            painter.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
            painter.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))

        painter.restore()

        # 文字回到屏幕像素：字号固定，位置由原图坐标换算
        self._paint_labels(painter, ox, oy, scale)

    def _paint_labels(self, painter, ox, oy, scale):
        font = QFont()
        font.setPixelSize(LABEL_FONT_PX)
        painter.setFont(font)
        metrics = QFontMetricsF(font)

        for letter, x0, _, y in overlay.slot_rows(self._debug,
                                                  self._frame_w or 1):
            lx, ly = overlay.slot_label_pos(x0, y, 1.0)
            painter.setPen(_pen(overlay.COLOR_SLOT, 1))
            painter.drawText(QPointF(ox + lx * scale,
                                     oy + ly * scale + metrics.ascent()),
                             letter)

        state = self._debug.get("state")
        if not state:
            return
        text = "[%s]" % str(state).upper()
        left, top, w, h, pad_x, pad_y = overlay.label_layout(
            1.0, metrics.horizontalAdvance(text), metrics.height())
        left = ox + left * scale
        top = oy + top * scale
        box = QRectF(left, top, w, h)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(*(overlay.COLOR_LABEL_BG + (210,))))
        painter.drawRoundedRect(box, 3, 3)
        painter.setPen(_pen(overlay.COLOR_LABEL_FG, 1))
        painter.drawText(QPointF(box.x() + pad_x, box.y() + pad_y
                                 + metrics.ascent()), text)


def _pen(color, width):
    """原图像素宽度的实线画笔。

    端点用方头（SquareCap）：PIL 的 `draw.line` 就是方头，虚线每一段多出
    半个线宽；换成默认的 FlatCap 后每段都会短 1px，整条竖带边框的 IoU
    会从 0.48 掉到更惨（S5.3 实测）。
    """
    pen = QPen(QColor(*color))
    pen.setWidthF(max(1.0, float(width)))
    pen.setCapStyle(Qt.SquareCap)
    pen.setJoinStyle(Qt.MiterJoin)
    return pen
