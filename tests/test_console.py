# -*- coding: utf-8 -*-
"""控制台镜像（S6b-6）：终端与日志页同口径、WebEngine 噪音过滤。"""

import os
import threading
import unittest
from io import StringIO

try:
    from PySide6.QtCore import QCoreApplication

    from ui.console import Tee, _pump_native, is_noise

    HAVE_QT = True
except ImportError:          # pragma: no cover - 没装 PySide6 时整组跳过
    HAVE_QT = False

NOISE = ("js: The resource https://lf-package-cn.feishucdn.com/obj/x.js was "
         "preloaded using link preload but not used within a few seconds from "
         "the window's load event. Please make sure it has an appropriate `as` "
         "value and it is preloaded intentionally.")


class FakeLogs(object):
    """替身：只提供 `append`，`_Relay` 连得上就行。"""

    def __init__(self):
        self.lines = []

    def append(self, text):
        self.lines.append(text)


@unittest.skipUnless(HAVE_QT, "需要 PySide6")
class TeeTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def make(self):
        stream = StringIO()
        logs = FakeLogs()
        relay = __import__("ui.console", fromlist=["_Relay"])._Relay(logs)
        return Tee(stream, relay), stream, logs

    def test_every_line_reaches_the_log_page(self):
        tee, stream, logs = self.make()
        tee.write("第一行\n第二行\n")
        self.assertEqual(["第一行", "第二行"], logs.lines)
        self.assertEqual("第一行\n第二行\n", stream.getvalue())

    def test_partial_line_waits_for_newline(self):
        tee, _stream, logs = self.make()
        tee.write("还没写完")
        self.assertEqual([], logs.lines)
        tee.write("了\n")
        self.assertEqual(["还没写完了"], logs.lines)

    def test_flush_pushes_the_tail(self):
        tee, _stream, logs = self.make()
        tee.write("没有换行的尾巴")
        tee.flush()
        self.assertEqual(["没有换行的尾巴"], logs.lines)

    def test_crlf_is_trimmed(self):
        tee, _stream, logs = self.make()
        tee.write("CRLF 结尾\r\n")
        self.assertEqual(["CRLF 结尾"], logs.lines)

    def test_webextension_noise_is_dropped_on_both_sides(self):
        """预加载抱怨在终端与日志页都不写：它只是刷屏。"""
        tee, stream, logs = self.make()
        tee.write(NOISE + "\n真正有价值的告警\n")
        self.assertEqual(["真正有价值的告警"], logs.lines)
        self.assertNotIn("preloaded using link preload", stream.getvalue())
        self.assertIn("真正有价值的告警", stream.getvalue())

    def test_blank_lines_do_not_reach_the_log_page(self):
        tee, _stream, logs = self.make()
        tee.write("\n   \n有内容\n")
        self.assertEqual(["有内容"], logs.lines)

    def test_stream_attributes_are_transparent(self):
        tee, _stream, _logs = self.make()
        self.assertTrue(hasattr(tee, "getvalue"))     # 透传到被包住的流
        self.assertEqual("", tee.getvalue())


class NoiseTest(unittest.TestCase):

    def test_marker_lines_are_noise(self):
        self.assertTrue(is_noise(NOISE))
        self.assertTrue(is_noise(
            "js: Please make sure it has an appropriate `as` value"))

    def test_regular_lines_are_not_noise(self):
        self.assertFalse(is_noise("[qt] QML 载入 0.83s 主题 light"))
        self.assertFalse(is_noise("内置浏览器提取到答案：A（等待 3.8s，稳定）"))


class NativePumpTest(unittest.TestCase):
    """原生 fd 2 的管道：写回失败不能停排。

    写回失败（pythonw 启动、控制台没了）时如果读线程退出，管道就没人排，
    64KB 满了之后任何写 fd 2 的线程（包括 GUI 线程里打的 Qt 告警）都会永久
    阻塞——用户看到的是“窗口未响应”。所以失败只丢那一行，日志照旧收。
    """

    def test_a_dead_sink_does_not_stop_the_relay(self):
        read_fd, write_fd = os.pipe()
        got = []
        thread = threading.Thread(target=_pump_native,
                                  args=(read_fd, 9999, got.append),
                                  daemon=True)
        thread.start()
        try:
            os.write(write_fd, "第一行\n第二行\n".encode("utf-8"))
            os.close(write_fd)
            write_fd = None
            thread.join(5.0)
        finally:
            if write_fd is not None:
                os.close(write_fd)
            os.close(read_fd)
        self.assertFalse(thread.is_alive(), "管道关了该收线")
        self.assertEqual(["第一行", "第二行"], got)

    def test_noise_is_dropped_on_the_native_path_too(self):
        read_fd, write_fd = os.pipe()
        got = []
        thread = threading.Thread(target=_pump_native,
                                  args=(read_fd, 9999, got.append),
                                  daemon=True)
        thread.start()
        try:
            os.write(write_fd, (NOISE + "\n该留下的一行\n").encode("utf-8"))
            os.close(write_fd)
            write_fd = None
            thread.join(5.0)
        finally:
            if write_fd is not None:
                os.close(write_fd)
            os.close(read_fd)
        self.assertEqual(["该留下的一行"], got)


if __name__ == "__main__":
    unittest.main()
