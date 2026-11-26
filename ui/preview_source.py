# -*- coding: utf-8 -*-
"""真机预览源（V4 S5.3）：后台线程节拍截帧，喂给 QML 的 PreviewItem。

为什么不用 `hooks.on_frame`：那是"答题时每轮一帧"，两轮之间隔着几秒；
预览要的是连续画面，与状态机节奏无关。S5.4 把两条都接上时——答题中
`on_frame` 给"这一轮判出来的帧"，预览线程给"此刻的样子"，谁后到显示谁。

锁与失败：截帧走 `AdbService.screencap()`（每次一个 adb 子进程，带超时），
S4 之后与状态机共用同一台设备时由 Device 的 adb 锁串行化；这里不持锁，
因为预览线程只在没有 Session 跑的时候独占（S5.4 起若同时跑，改走 Device）。
连续失败到上限就退出线程，UI 停在最后一帧——不让拔掉的设备把日志刷满。
"""

import threading

from adb_service import AdbError

# 抓完一张就抓下一张（screencap 本身约 0.2s，实际 4~5fps）；
# 只在上一次失败后按 FAIL_BACKOFF_S 退避，避免设备掉线时空转
PREVIEW_INTERVAL_S = 0.05
FAIL_BACKOFF_S = 1.0
MAX_FAILURES = 3


def make_adb():
    """默认的 adb 服务。单独抽成函数便于测试注入假实现。"""
    from adb_service import AdbService
    return AdbService()


class PreviewSource:
    """一路真机画面。`start()` 起线程，`stop()` 收尾（可重复调）。"""

    def __init__(self, adb=None, on_frame=None, on_status=None,
                 interval=PREVIEW_INTERVAL_S, max_failures=MAX_FAILURES):
        self._adb = adb
        self._on_frame = on_frame
        self._on_status = on_status or (lambda message: None)
        self._interval = interval
        self._fail_backoff = FAIL_BACKOFF_S
        self._max_failures = max_failures
        self._stop = threading.Event()
        self._thread = None
        self.device_name = ""

    # ------------------------------------------------------------------
    def start(self):
        """起后台线程；重复调用是空操作。"""
        if self._thread is not None:
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop,
                                        name="qt-preview", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout=2.0):
        """请求退出并等线程收尾；超时也不抛（daemon 线程不挡进程退出）。"""
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout)

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------
    def _loop(self):
        adb = self._adb if self._adb is not None else make_adb()
        if adb is None:
            self._on_status("预览未启动：没有 adb 服务")
            return
        try:
            adb.ensure_adb()
            devices = adb.list_devices()
        except AdbError as e:
            self._on_status("预览未启动：%s" % e)
            return
        if not devices:
            self._on_status("预览未启动：没有已连接的设备")
            return

        serial, model = devices[0]
        adb.serial = serial
        self.device_name = "%s %s" % (model, serial)
        self._on_status("预览已连接 %s" % self.device_name)

        failures = 0
        while not self._stop.is_set():
            try:
                frame = adb.screencap()
            except AdbError as e:
                failures += 1
                if failures >= self._max_failures:
                    self._on_status("预览已停止：%s" % e)
                    return
                self._stop.wait(self._fail_backoff)
                continue
            failures = 0
            if self._on_frame is not None and frame is not None:
                self._on_frame(frame)
            self._stop.wait(self._interval)
