# -*- coding: utf-8 -*-
"""断线自愈的重连循环（V4 S8，功能 6b）。

三层的分工刻意做成这样，谁都不越界：

- `adb_service.AdbService` 只会把命令跑起来，失败一律 `AdbError`（它不知道
  这次失败重不重要）；
- `core.device.Device` 回答**这一帧为什么没拿到**：`Device.offline` 由
  `looks_offline()` 判出来，普通解码失败、锁超时都不置位；
- 本模块回答**要不要等、等多久、多久试一次**：轮询 `list_devices`（2s），
  `reconnect()` 每 15s 一次，超过 `reconnect_timeout_min` 才放弃；
- `Session` 夹在中间：看到 `Device.offline` 就暂停，等回来再继续当前题。

为什么判定靠关键词而不是异常类型：同一件事（设备不见了）在 adb 侧有好几种
面孔，真机（adb 1.0.41 / Windows）实测至少五种——`device offline`、
`no devices/emulators found`、`device 'XXX' not found`、`device unauthorized`、
`error: closed`。反过来，“截图数据解码失败”“adb 命令超时”是另一回事，仍该
按原来的连续失败计数处理，不能因为一次卡顿就空等十分钟。
"""

import re
import time

from adb_service import AdbError
from config import (DEFAULT_RECONNECT_TIMEOUT_MIN, RECONNECT_POLL_S,
                    RECONNECT_TRY_S)
from core.hooks import NULL_HOOKS, emit

# adb 说“设备不在”的几种口吻；`[^']*` 里是机型序列号
_OFFLINE_RE = re.compile(
    r"device offline"
    r"|no devices/emulators found"
    r"|device '[^']*' not found"
    r"|device not found"
    r"|device unauthorized"
    r"|error: closed",
    re.IGNORECASE,
)


def looks_offline(text):
    """这句 adb 报错是不是“设备不在了”（掉线 / 服务刚起 / 被另一台顶掉）。"""
    return bool(_OFFLINE_RE.search(str(text or "")))


class Reconnector(object):
    """等设备回来：轮询设备列表，按节奏 `adb reconnect`，到点或叫停就放弃。

    时钟、等待、停止信号全部注入，测试里一秒都不真睡；`on_attempt(count)`
    给外壳更新“正在重连 (n)”。
    """

    def __init__(self, adb, hooks=None, clock=None, sleep=None,
                 stop_event=None, poll_s=RECONNECT_POLL_S,
                 try_s=RECONNECT_TRY_S,
                 timeout_s=DEFAULT_RECONNECT_TIMEOUT_MIN * 60.0,
                 on_attempt=None):
        self.adb = adb
        self.hooks = hooks if hooks is not None else NULL_HOOKS
        self._clock = clock if clock is not None else time.monotonic
        # 停止信号同时也是默认的等待方式：`Event.wait(n)` 能被“停止”立刻叫醒
        self.stop_event = stop_event
        if sleep is not None:
            self._sleep = sleep
        elif stop_event is not None:
            self._sleep = stop_event.wait
        else:
            self._sleep = time.sleep
        self._poll_s = max(0.1, float(poll_s))
        self._try_s = max(0.0, float(try_s))
        # 公开：`Session` 打“最多等 N 分钟”那行日志要读它
        self.timeout_s = max(0.0, float(timeout_s))
        self._on_attempt = on_attempt

    # ------------------------------------------------------------------
    def _log(self, message):
        emit(self.hooks, "on_log", message)

    def _stopped(self):
        return self.stop_event is not None and self.stop_event.is_set()

    # ------------------------------------------------------------------
    def online(self):
        """这台设备现在在不在（`list_devices` 里有没有它）。

        查列表本身也可能失败（服务刚被杀、adb 没了）：一律当“还没回来”，
        下一轮再问——重连循环不该因为一次查询异常就放弃。
        """
        adb = self.adb
        if adb is None:
            return False
        try:
            devices = list(adb.list_devices() or [])
        except Exception:                  # noqa: BLE001 —— 查询失败＝还没回来
            return False
        serial = getattr(adb, "serial", None)
        if not serial:
            return bool(devices)           # 没认准哪一台：有一台就当回来了
        return any(name == serial for name, _model in devices)

    def wait_online(self):
        """阻塞到设备回来；返回 True = 回来了，False = 超时或被叫停。"""
        started = self._clock()
        tries = 0
        last_try = None
        while True:
            if self._stopped():
                self._log("已收到停止请求，不再等设备。")
                return False
            if self.online():
                self._say_recovered(started, tries)
                return True
            now = self._clock()
            waited = now - started
            if waited >= self.timeout_s:
                self._log("设备离线超过 %.0f 分钟仍未恢复，本次任务停止。"
                          % (self.timeout_s / 60.0))
                return False
            if last_try is None or now - last_try >= self._try_s:
                tries += 1
                last_try = now
                self._try_reconnect(tries, waited)
            self._sleep(self._poll_s)

    # ------------------------------------------------------------------
    def _try_reconnect(self, count, waited):
        """叫一次 `adb reconnect` 并打一行时间线（失败也照打，附原因）。"""
        reason = ""
        reconnect = getattr(self.adb, "reconnect", None)
        if reconnect is not None:
            try:
                reconnect()
            except AdbError as e:
                reason = "：" + str(e)
        self._log("设备离线，正在重连（第 %d 次，已等 %.0fs）%s"
                  % (count, waited, reason))
        if self._on_attempt is not None:
            try:
                self._on_attempt(count)
            except Exception as e:         # noqa: BLE001 —— 外壳回调不许掀翻重连
                self._log("重连进度回调失败（可忽略）：%s" % e)

    def _say_recovered(self, started, tries):
        """恢复那一行只在“真的等过”时才说，免得每轮都刷一句。"""
        waited = self._clock() - started
        if not tries and waited < self._poll_s:
            return
        self._log("设备已恢复（等了 %.0fs，重连 %d 次），继续本题。"
                  % (waited, tries))
