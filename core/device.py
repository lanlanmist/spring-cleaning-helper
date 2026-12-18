# -*- coding: utf-8 -*-
"""手机侧唯一入口：adb 调用 + 互斥锁 + 异常转日志（V4 S4.1）。

S4 之前，“点一下手机”这件事散在三个 mixin 里：每处都自己
`adb_lock.acquire(timeout=...)`、自己 `except AdbError`、自己拼一句日志。
搬进 `core` 之后只留这一个类，`Session` 不认识 `adb_service` 的异常，
也不认识锁——换掉手机（FakeAdb）只需要换掉这里注入的对象。

两种失败语义刻意不同（沿用 V3.4 的实测经验）：

- `screencap()` 失败返回 None：主循环据此记一次“本轮失败”，连续多次才停；
- `tap()/swipe()` 失败返回 False：调用方决定是放弃本题还是继续。

S8 起 `screencap()` 还多写一个 `offline`：这次失败是不是“设备不在了”。
它只做判定（`core.reconnect.looks_offline`），不等着、不重试——重连的节奏
在 `core.reconnect.Reconnector`，`Session` 负责把两者接起来。

日志一律走 `hooks.on_log`（见 core/hooks.py 的契约），不回显 print。
"""

import threading

from adb_service import AdbError
from config import ADB_TIMEOUT
from core.hooks import NULL_HOOKS, emit
from core.reconnect import looks_offline
from layout_profile import DEFAULT_LAYOUT


class Device:
    """一台手机：截图、点击、滑动。"""

    def __init__(self, adb, hooks=None, lock=None, timeout=ADB_TIMEOUT):
        self.adb = adb
        self.hooks = hooks if hooks is not None else NULL_HOOKS
        # 预览线程与状态机共用一条 adb 连接，必须互斥；由调用方决定是否
        # 与本进程的预览线程共享同一把锁
        self.lock = lock if lock is not None else threading.Lock()
        self.timeout = timeout
        # 最近一次截图是不是“设备不在了”（S8：Session 据此决定暂停等重连）
        self.offline = False

    # ------------------------------------------------------------------
    def _log(self, message):
        emit(self.hooks, "on_log", message)

    def screen_size(self):
        """设备物理分辨率 (w, h)；查不到返回 None（仅日志，不抛）。"""
        try:
            return self.adb.get_resolution()
        except AdbError as e:
            self._log(f"读取分辨率失败：{e}")
            return None

    # ------------------------------------------------------------------
    def screencap(self):
        """加锁截一帧（RGB，`(h, w, 3)`）；拿不到锁或失败都返回 None。

        `offline` 只在 adb 明说“设备不在了”时为真（见 `looks_offline`）：
        锁超时、解码失败都只是这一次的事，仍按原来的失败计数处理。
        """
        if not self.lock.acquire(timeout=self.timeout):
            self._log("等待 adb 锁超时，本轮跳过截图。")
            return None
        try:
            frame = self.adb.screencap()
        except AdbError as e:
            self.offline = looks_offline(str(e))
            self._log(f"截图失败：{e}")
            return None
        finally:
            self.lock.release()
        self.offline = False
        return frame

    def tap(self, pos, name=""):
        """点击 (x, y)；`name` 只用于日志（“确定”“选项 B”）。"""
        if not pos:
            self._log(f"未能定位“{name}”的位置。" if name else "点击位置为空。")
            return False
        try:
            self.adb.tap(*pos)
        except AdbError as e:
            self._log(f"点击“{name}”失败：{e}" if name else f"点击失败：{e}")
            return False
        where = f" ({int(pos[0])}, {int(pos[1])})"
        self._log(f"已点击“{name}”{where}" if name else f"已点击{where}")
        return True

    def swipe(self, x1, y1, x2, y2, duration_ms=400):
        """加锁滑动；失败返回 False。"""
        if not self.lock.acquire(timeout=self.timeout):
            self._log("等待 adb 锁超时，本次滑动跳过。")
            return False
        try:
            self.adb.swipe(x1, y1, x2, y2, duration_ms)
        except AdbError as e:
            self._log(f"滑动失败：{e}")
            return False
        finally:
            self.lock.release()
        return True

    def scroll(self, frame_w, frame_h, reverse=False):
        """滑动答题页：默认上滑让页面下滚（露出下方内容），reverse 反向。"""
        layout = DEFAULT_LAYOUT
        x = frame_w / 2
        y_from = frame_h * (layout.scroll_to_ratio if reverse
                            else layout.scroll_from_ratio)
        y_to = frame_h * (layout.scroll_from_ratio if reverse
                          else layout.scroll_to_ratio)
        return self.swipe(x, y_from, x, y_to, 400)
