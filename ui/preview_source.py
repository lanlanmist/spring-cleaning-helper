# -*- coding: utf-8 -*-
"""真机预览源（V4 S5.3）：后台线程节拍截帧，喂给 QML 的 PreviewItem。

为什么不用 `hooks.on_frame`：那是"答题时每轮一帧"，两轮之间隔着几秒；
预览要的是连续画面，与状态机节奏无关。S5.4 把两条都接上时——答题中
`on_frame` 给"这一轮判出来的帧"，预览线程给"此刻的样子"，谁后到显示谁。

锁与失败：截帧走 `AdbService.screencap()`（每次一个 adb 子进程，带超时），
S4 之后与状态机共用同一台设备时由 Device 的 adb 锁串行化；这里不持锁，
因为预览线程只在没有 Session 跑的时候独占（S5.4 起若同时跑，改走 Device）。
连续失败到上限就退出线程，UI 停在最后一帧——不让拔掉的设备把日志刷满。

S5.4 起设备页可以选第二台：`switch()` 只改“要预览哪台”并叫醒线程，
由线程自己重新挑设备——**不在调用线程里 join**。原来的
`stop(timeout=1.0) + start()` 会在设备页点“连接”时把 GUI 线程卡最多 1 秒
（真机实测两次 >300ms 不应消息），所以 S5.4 收尾改成这一套。
"""

import threading
import time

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
        self._wake = threading.Event()     # 换设备：叫醒正在退避/等待的线程
        self._thread = None
        self._serial = ""          # 设备页选中的序列号；空串=取列表第一台
        self.device_name = ""

    # ------------------------------------------------------------------
    def start(self):
        """起后台线程；已经活着就是空操作（线程自己退出后可以再起）。"""
        if self.running:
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

    def set_serial(self, serial):
        """指定要预览的设备（不叫醒线程；下一次 `start()` 才生效）。"""
        self._serial = "" if serial is None else str(serial)

    def switch(self, serial):
        """换预览设备：只排队，线程自己接手，调用方零等待。

        原来这里是 `stop(timeout=1.0)` + `start()`：`stop()` 要 join 预览
        线程，而它可能正卡在一次 adb screencap 里——设备页点“连接”后窗口
        会僵最多 1 秒。现在只改目标 + 叫醒，线程在下一个循环重新挑设备。
        """
        target = "" if serial is None else str(serial)
        if target == self._serial and self.running:
            return
        self._serial = target
        self._wake.set()
        if not self.running:
            self.start()

    def _pick(self, devices):
        """按 set_serial 挑设备；没指定取第一台，指定的不在线返回 None。"""
        if not self._serial:
            return devices[0]
        for item in devices:
            if item[0] == self._serial:
                return item
        return None

    # ------------------------------------------------------------------
    def _idle(self, seconds):
        """等一小会儿；停止或换设备能立刻叫醒（退避 1s 时这一点很重要）。"""
        deadline = time.monotonic() + seconds
        while not self._stop.is_set() and not self._wake.is_set():
            left = deadline - time.monotonic()
            if left <= 0:
                return
            self._stop.wait(min(left, 0.02))

    def _attach(self, adb):
        """按 `_serial` 挑一台并绑到 adb 上；挑不到说一句为什么、返回 None。"""
        try:
            devices = adb.list_devices()
        except AdbError as e:
            self._on_status("预览未启动：%s" % e)
            return None
        if not devices:
            self._on_status("预览未启动：没有已连接的设备")
            return None

        picked = self._pick(devices)
        if picked is None:
            self._on_status("预览未启动：指定的设备 %s 不在线" % self._serial)
            return None

        serial, model = picked
        adb.serial = serial
        self.device_name = "%s %s" % (model, serial)
        self._on_status("预览已连接 %s" % self.device_name)
        return picked

    def _pump(self, adb):
        """抓帧直到被叫醒。返回 False 表示这个线程该收了。"""
        failures = 0
        while not self._stop.is_set() and not self._wake.is_set():
            try:
                frame = adb.screencap()
            except AdbError as e:
                failures += 1
                if failures >= self._max_failures:
                    self._on_status("预览已停止：%s" % e)
                    return False
                self._idle(self._fail_backoff)
                continue
            failures = 0
            if self._on_frame is not None and frame is not None:
                self._on_frame(frame)
            self._idle(self._interval)
        return not self._stop.is_set()

    def _loop(self):
        adb = self._adb if self._adb is not None else make_adb()
        if adb is None:
            self._on_status("预览未启动：没有 adb 服务")
            return
        try:
            adb.ensure_adb()
        except AdbError as e:
            self._on_status("预览未启动：%s" % e)
            return

        while not self._stop.is_set():
            self._wake.clear()
            if self._attach(adb) is None:
                return
            if not self._pump(adb):
                return
