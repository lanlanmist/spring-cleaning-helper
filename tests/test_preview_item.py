# -*- coding: utf-8 -*-
"""预览画布（V4 S5.3）：帧转换、叠加层与 PIL 版同源、跨线程、预览源。

比对口径：叠加层**几何**必须与 core.overlay 的 PIL 版一致（同一份纯函数
算坐标），因此断言"某个元素确实落在预期位置"。字体与抗锯齿各平台不同，
不比整张图；取色时允许 ±2 像素的邻域，避开抗锯齿把线条边缘混成中间色。
"""

import os
import threading
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image

from core.overlay import (COLOR_BAND, COLOR_CLICK, COLOR_OCR, COLOR_SLOT,
                          render_overlay)

try:
    from PySide6.QtCore import QCoreApplication, QRectF
    from PySide6.QtGui import QGuiApplication, QImage, QPainter

    import ui.app as qt_app                                  # noqa: F401
    from ui.preview_item import PreviewItem, fit_rect, qimage_from_rgb
    from ui.preview_source import PreviewSource

    HAVE_QT = True
except ImportError:          # pragma: no cover - 只在没装 PySide6 时走
    HAVE_QT = False

W, H = 300, 400
WHITE = (255, 255, 255)

DEBUG = {
    "ocr_boxes": [[[10, 20], [90, 20], [90, 40], [10, 40]]],
    "band": (0, 0, 60, H),
    "slots": [("A", 100), ("B", 160)],
    "click": (150, 200),
    "state": "question",
}

# 几何比对用这份：左上角的状态胶囊宽度随字体变（PIL 6px/字 vs Qt 实际字体），
# 会盖住 x<84 那一段，比“线条落点”时把它拿掉；胶囊本身单独断言。
GEOM_DEBUG = {k: v for k, v in DEBUG.items() if k != "state"}


def blank_frame():
    return np.full((H, W, 3), 255, np.uint8)


def to_array(image):
    """QImage → (h, w, 3) uint8（按行跨度切片，别让对齐填充混进来）。"""
    img = image.convertToFormat(QImage.Format_RGB888)
    buf = np.frombuffer(bytes(img.constBits()), np.uint8)
    buf = buf.reshape(img.height(), img.bytesPerLine())[:, :img.width() * 3]
    return buf.reshape(img.height(), img.width(), 3)


def has_color_near(image, point, color, radius=2):
    """点在邻域内是否出现该颜色（抗锯齿会让边缘像素混色）。"""
    arr = to_array(image)
    x0, y0 = point
    for y in range(max(0, y0 - radius), min(arr.shape[0], y0 + radius + 1)):
        for x in range(max(0, x0 - radius), min(arr.shape[1], x0 + radius + 1)):
            if tuple(int(v) for v in arr[y, x]) == tuple(color):
                return True
    return False


def render_qt(debug, frame=None, size=(W, H), antialias=False):
    """把 PreviewItem 直接画到一张同尺寸 QImage 上（不经窗口）。

    默认关抗锯齿：PIL 版就是硬边，只有关掉它才能逐像素对齐，
    “与 Tk 版一致”才有可验证的含义。开 AA 的路径另有用例垫。
    """
    item = PreviewItem()
    item.setAntialiasing(antialias)
    image = qimage_from_rgb(blank_frame() if frame is None else frame)
    item._apply_frame(image, debug, "question")
    out = QImage(size[0], size[1], QImage.Format_RGB888)
    out.fill(0)
    painter = QPainter(out)
    item.paint_over(painter, QRectF(0, 0, size[0], size[1]))
    painter.end()
    return out


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class FrameConvertTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_rgb_roundtrip(self):
        frame = np.zeros((6, 5, 3), np.uint8)
        frame[0, 0] = (12, 34, 56)
        image = qimage_from_rgb(frame)
        self.assertEqual((5, 6), (image.width(), image.height()))
        self.assertEqual(12, image.pixelColor(0, 0).red())
        self.assertEqual(34, image.pixelColor(0, 0).green())
        self.assertEqual(56, image.pixelColor(0, 0).blue())

    def test_non_contiguous_slice(self):
        """切片出来的视图 strides 不对，直接喂 QImage 会读成斜的。"""
        frame = np.zeros((8, 10, 3), np.uint8)
        frame[:, :, 0] = 200
        view = frame[:, ::2]
        image = qimage_from_rgb(view)
        self.assertEqual((5, 8), (image.width(), image.height()))
        self.assertEqual(200, image.pixelColor(4, 7).red())

    def test_grayscale_expanded(self):
        image = qimage_from_rgb(np.full((4, 3), 77, np.uint8))
        self.assertEqual((3, 4), (image.width(), image.height()))
        color = image.pixelColor(2, 3)
        self.assertEqual((77, 77, 77),
                         (color.red(), color.green(), color.blue()))

    def test_bad_shape_rejected(self):
        with self.assertRaises(ValueError):
            qimage_from_rgb(np.zeros((4, 4, 2), np.uint8))

    def test_source_array_untouched(self):
        """转换是拷贝：改原数组不能影响已转好的 QImage。"""
        frame = np.zeros((4, 4, 3), np.uint8)
        image = qimage_from_rgb(frame)
        frame[:, :, 1] = 255
        self.assertEqual(0, image.pixelColor(1, 1).green())


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class FitRectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_letterbox_both_sides(self):
        """竖屏画面放进方形槽：左右留边，高度撑满。"""
        rect, scale = fit_rect(QRectF(0, 0, 100, 100), 100, 200)
        self.assertAlmostEqual(0.5, scale)
        self.assertAlmostEqual(25.0, rect.x())
        self.assertAlmostEqual(0.0, rect.y())
        self.assertAlmostEqual(50.0, rect.width())
        self.assertAlmostEqual(100.0, rect.height())

    def test_degenerate_size(self):
        rect, scale = fit_rect(QRectF(10, 10, 100, 100), 0, 0)
        self.assertEqual(1.0, scale)
        self.assertEqual(10.0, rect.x())


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class OverlayParityTest(unittest.TestCase):
    """同一份 debug：Qt 画的元素必须落在 PIL 版的同一处。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.qt = render_qt(GEOM_DEBUG)
        self.pil = render_overlay(Image.fromarray(blank_frame()), GEOM_DEBUG)

    def test_each_element_present(self):
        pil = np.asarray(self.pil)
        qt = to_array(self.qt)
        for color, name in ((COLOR_OCR, "OCR 框"), (COLOR_BAND, "竖带"),
                            (COLOR_SLOT, "槽位线"), (COLOR_CLICK, "点击点")):
            self.assertGreater(
                int(np.all(pil == np.array(color), axis=2).sum()), 0,
                "PIL 版没画" + name)
            self.assertGreater(
                int(np.all(qt == np.array(color), axis=2).sum()), 0,
                "Qt 版没画" + name)

    def test_click_marker_at_same_spot(self):
        self.assertTrue(has_color_near(self.qt, (150, 200), COLOR_CLICK))
        self.assertEqual(COLOR_CLICK, self.pil.getpixel((150, 200)))

    def test_slot_line_at_same_row(self):
        """槽位横线在 y=100、只在竖带内。"""
        self.assertTrue(has_color_near(self.qt, (30, 100), COLOR_SLOT))
        self.assertFalse(has_color_near(self.qt, (120, 100), COLOR_SLOT))
        self.assertFalse(has_color_near(self.qt, (30, 130), COLOR_SLOT))

    def test_ocr_box_corner_on_edge(self):
        """OCR 框的左边线在 x=10、上边线在 y=20。"""
        self.assertTrue(has_color_near(self.qt, (10, 30), COLOR_OCR))
        self.assertTrue(has_color_near(self.qt, (80, 20), COLOR_OCR))

    def test_state_label_in_top_left(self):
        """判态文字落在左上角，且不往图中央横。"""
        qt = render_qt(DEBUG)
        corner = to_array(qt)[12, 12]
        self.assertLess(int(corner[0]), 120, "左上角应有胶囊底色")
        self.assertEqual(WHITE, tuple(int(v) for v in to_array(qt)[300, 200]))

    def test_band_border_on_left_edge(self):
        self.assertTrue(has_color_near(self.qt, (0, 200), COLOR_BAND))

    def test_untouched_pixels_stay_white(self):
        """叠加层之外必须是原帧（不能整张图刷底）。"""
        self.assertEqual(WHITE, tuple(int(v) for v in
                                      to_array(self.qt)[380, 280]))

    def test_empty_debug_draws_nothing(self):
        qt = render_qt({})
        arr = to_array(qt)
        self.assertTrue(np.all(arr == 255), "无 debug 时不该画任何东西")

    def test_no_frame_draws_nothing(self):
        item = PreviewItem()
        out = QImage(W, H, QImage.Format_RGB888)
        out.fill(0)
        painter = QPainter(out)
        item.paint_over(painter, QRectF(0, 0, W, H))
        painter.end()
        self.assertEqual(0, int(to_array(out)[0, 0, 0]))

    def test_antialias_on_still_draws(self):
        """产品默认开 AA：颜色被边缘混合后不再纯色，但必须仍看得出元素。"""
        qt = render_qt(GEOM_DEBUG, antialias=True)
        self.assertTrue(has_color_near(qt, (150, 200), COLOR_CLICK))
        self.assertTrue(has_color_near(qt, (30, 100), COLOR_SLOT))

    def test_scaled_paint_keeps_aspect(self):
        """缩到 150×200 画：元素跟着缩，不能画到框外。"""
        qt = render_qt(GEOM_DEBUG, size=(150, 200))
        self.assertTrue(has_color_near(qt, (75, 100), COLOR_CLICK, radius=3))
        self.assertFalse(has_color_near(qt, (140, 190), COLOR_CLICK, radius=1))


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class PreviewItemThreadTest(unittest.TestCase):
    """帧从工作线程来（hooks.on_frame 就是那种线程）。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_set_frame_from_worker_thread(self):
        item = PreviewItem()
        self.assertFalse(item.property("hasFrame"))
        worker = threading.Thread(
            target=lambda: item.setFrame(np.zeros((12, 8, 3), np.uint8),
                                         {"state": "result"}, "result"))
        worker.start()
        worker.join(2)
        QCoreApplication.processEvents()
        self.assertTrue(item.property("hasFrame"))
        self.assertEqual("8x12", item.property("frameSize"))
        self.assertEqual("result", item.property("role"))

    def test_clear_returns_to_placeholder(self):
        item = PreviewItem()
        item._apply_frame(qimage_from_rgb(np.zeros((4, 4, 3), np.uint8)), {}, "")
        item.clear()
        QCoreApplication.processEvents()
        self.assertFalse(item.property("hasFrame"))


class FakeAdb:
    """只实现预览源用到的三个方法。"""

    def __init__(self, devices=None, error=None):
        self.devices = devices if devices is not None else []
        self.error = error
        self.serial = None
        self.shots = 0

    def ensure_adb(self):
        pass

    def list_devices(self):
        return self.devices

    def screencap(self):
        self.shots += 1
        if self.error:
            from adb_service import AdbError
            raise AdbError(self.error)
        return np.zeros((4, 4, 3), np.uint8)


class PreviewSourceTest(unittest.TestCase):
    """不依赖 PySide6：预览源本身只是线程 + 回调。"""

    def test_no_device_reports_and_keeps_retrying(self):
        """没有设备只报一句，线程不退：插上就该自己好。

        S6b-6 之前这里是“报完就退”，启动那一刻 adb 还没枚举出设备时
        预览就永久停在“等待设备画面”，日志里也没有痕迹。
        """
        status = []
        source = PreviewSource(adb=FakeAdb([]), on_status=status.append,
                               retry_backoff=0.05)
        source.start()
        try:
            self._wait_status(status, "没有已连接")
            self.assertTrue(source.running, "没设备时不该退线程")
        finally:
            source.stop()

    def test_device_appearing_later_starts_the_frames(self):
        """先没设备、后插上：不用点连接，预览自己开始出帧。"""
        devices = []
        got = threading.Event()
        source = PreviewSource(adb=FakeAdb(devices),
                               on_frame=lambda frame: got.set(),
                               interval=0.01, retry_backoff=0.02)
        source.start()
        try:
            time.sleep(0.1)
            devices.append(("SERIAL", "PCT_AL10"))
            self.assertTrue(got.wait(3.0), "设备出现后应自动出帧")
        finally:
            source.stop()

    def test_frames_flow_then_stop(self):
        got = threading.Event()
        frames = []
        adb = FakeAdb([("SERIAL", "PCT_AL10")])

        def on_frame(frame):
            frames.append(frame)
            got.set()

        source = PreviewSource(adb=adb, on_frame=on_frame, interval=0.01)
        source.start()
        self.assertTrue(got.wait(3.0), "没收到第一帧")
        source.stop()
        self.assertFalse(source.running)
        self.assertEqual("SERIAL", adb.serial)
        self.assertEqual((4, 4, 3), frames[0].shape)

    def test_repeated_failures_keep_retrying(self):
        """截图连续失败：报一次“继续重试”，线程留着。"""
        status = []
        source = PreviewSource(adb=FakeAdb([("S", "M")], error="拔掉了"),
                               on_status=status.append, max_failures=2,
                               retry_backoff=0.05)
        source.start()
        try:
            self._wait_status(status, "继续重试")
            self.assertTrue(source.running, "失败不该退线程")
        finally:
            source.stop()

    def test_stop_is_idempotent(self):
        source = PreviewSource(adb=FakeAdb([]), retry_backoff=0.05)
        source.start()
        time.sleep(0.15)
        source.stop()
        source.stop()
        self.assertFalse(source.running)

    def test_switch_does_not_block_caller(self):
        """`switch()` 只排队：线程正卡在一次慢截帧里，调用方也要立刻返回。

        原来设备页点“连接”走的是 stop(1.0)+start()：GUI 线程跟着 join，
        窗口就那么僵一下（真机实测两次 >300ms 不应消息）。
        """

        class SlowAdb(FakeAdb):
            def screencap(self):
                time.sleep(0.4)
                return super().screencap()

        adb = SlowAdb([("A", "M1"), ("B", "M2")])
        source = PreviewSource(adb=adb, interval=0.01)
        source.start()
        time.sleep(0.15)                 # 已经走进 screencap 了
        started = time.time()
        source.switch("B")
        self.assertLess(time.time() - started, 0.2, "switch 阻塞了调用方")
        deadline = time.time() + 3.0     # 线程接手后绑到新设备
        while time.time() < deadline and adb.serial != "B":
            time.sleep(0.02)
        self.assertEqual("B", adb.serial)
        source.stop()

    def test_thread_recovers_after_failures_clear(self):
        """失败自己会好：不让用户先点一次连接。"""

        class FlakyAdb(FakeAdb):
            allow = False

            def screencap(self):
                if not self.allow:
                    from adb_service import AdbError
                    raise AdbError("拔掉了")
                return super().screencap()

        adb = FlakyAdb([("S", "M")])
        source = PreviewSource(adb=adb, max_failures=2, retry_backoff=0.02,
                               interval=0.01)
        source.start()
        try:
            time.sleep(0.3)                    # 让它先失败一阵（退避 1s 一轮）
            before = adb.shots
            adb.allow = True
            deadline = time.time() + 3.0
            while time.time() < deadline and adb.shots <= before:
                time.sleep(0.02)
            self.assertGreater(adb.shots, before, "恢复后没继续截图")
            self.assertTrue(source.running)
        finally:
            source.stop()

    @staticmethod
    def _wait_status(status, fragment, timeout=3.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(fragment in line for line in status):
                return
            time.sleep(0.02)
        raise AssertionError("没等到状态：%r（已有 %r）" % (fragment, status))


if __name__ == "__main__":
    unittest.main()
