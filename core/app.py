# -*- coding: utf-8 -*-
"""一次运行的组装与落盘现场：任务目录、导出器、截图命名（V4 S4.5）。

S4.4 之后「怎么答题」全在 `core.session.Session`，但「从哪来、存到哪」仍散
在 Tk 外壳里：任务目录怎么命名、导出器与截图目录何时建、截图文件叫什么。
这几件事与 Tk 无关（纯 os + PIL），Qt 外壳同样要用，所以提到 core：

- `RunWorkspace.open()`：按参数快照的三个开关建本次任务目录；
- `RunWorkspace.save_shot()`：q / 判分 / ai 三种前缀与序号，与 V3.4 一致；
- `build_session()`：把 adb、hooks、答题来源与现场组装成一个 Session；
  S7.8 起它还按 `supermode.data_source` 决定要不要顺带注入 CDP 取题通道。

外壳只负责「用户点开始那一刻」的参数快照与依赖注入，不再重复这些约定。
"""

import os
import time

from PIL import Image

from core import cdp as cdp_module
from core.device import Device
from core.exporter import SessionExporter
from core.session import SHOT_AI, SHOT_QUESTION, SHOT_RESULT, Session

SHOT_PREFIX = {SHOT_QUESTION: "q", SHOT_RESULT: "", SHOT_AI: "ai"}
SHOT_LABEL = {SHOT_QUESTION: "题目", SHOT_RESULT: "判分", SHOT_AI: "AI 页面"}


def _quiet(message):
    """不传 log 时的默认日志口：静默（离屏调用与测试用）。"""


class RunWorkspace:
    """本次运行的文件现场；字段为 None 表示该项未启用。

    题目记录与截图共用一个以开始时间命名的任务目录：暂停/继续/断线重连
    都写同一个，三个开关全关时连目录都不建。
    """

    def __init__(self, run_dir=None, shot_dir=None, exporter=None, log=None):
        self.run_dir = run_dir
        self.shot_dir = shot_dir
        self.exporter = exporter        # add() / finalize()；None = 不记录
        self._log = log if log is not None else _quiet

    @classmethod
    def open(cls, root_dir, config, log=None):
        """按参数快照建目录；任何一步失败都不抛出，只降级并写日志。"""
        log = log if log is not None else _quiet
        want_dir = (config.save_records or config.save_shots
                    or config.save_questions)
        if not want_dir:
            return cls(log=log)
        run_dir = os.path.join(root_dir, time.strftime("%Y%m%d_%H%M%S"))
        try:
            os.makedirs(run_dir, exist_ok=True)
        except OSError as e:
            log(f"任务目录创建失败，本次不记录题目也不截图：{e}")
            return cls(log=log)

        exporter = None
        shot_dir = None
        if config.save_records:
            exporter = SessionExporter(run_dir, on_warn=log)
            log(f"题目与答案将保存到：{run_dir}/")
        if config.save_shots or config.save_questions:
            candidate = os.path.join(run_dir, "截图")
            try:
                os.makedirs(candidate, exist_ok=True)
            except OSError as e:
                log(f"截图目录创建失败，已禁用截图：{e}")
            else:
                shot_dir = candidate
                if config.save_shots:
                    log(f"判分截图将保存到：{shot_dir}/")
                if config.save_questions:
                    log(f"题目截图将保存到：{shot_dir}/"
                        "（q 开头；读不到答案时另存 ai 开头的 AI 页面图）")
        return cls(run_dir, shot_dir, exporter, log=log)

    def save_shot(self, role, frame, index):
        """存一帧到本次的截图目录：题目带 q、判分无前缀、AI 页面带 ai。"""
        if frame is None or not self.shot_dir:
            return
        name = f"{SHOT_PREFIX[role]}{index:03d}_{time.strftime('%H%M%S')}.png"
        try:
            Image.fromarray(frame).save(os.path.join(self.shot_dir, name))
        except (OSError, ValueError) as e:
            self._log(f"{SHOT_LABEL[role]}截图保存失败：{e}")
            return
        self._log(f"{SHOT_LABEL[role]}截图已保存：{name}")

    def ai_shot_saver(self, stats):
        """给 AiBridge 用的单帧入口：失败图属于正在答的那一题，与题图同序号。"""
        def save(frame):
            self.save_shot(SHOT_AI, frame, stats["answered"] + 1)
        return save


def build_session(adb, config, hooks, *, answerer, workspace=None,
                  device=None, lock=None, clock=None, waiter=None,
                  stop_event=None, ready=None, shot_saver=None,
                  flow_factory=None, cdp=None, essay_answerer=None):
    """把一次运行的现场装成 Session。

    `device` 不传时按 adb + hooks 新建（`lock` 与预览线程共用同一把）；
    `workspace` 为空表示本轮不记录任何文件，此时 exporter/shot_saver 都为空；
    `flow_factory(device)` 给超能模式用：Session 自己不造 Spine，由外壳决定
    挂不挂编排，但设备必须是同一个（预览、答题、编排共用一个串口）。

    `cdp` 不传且参数快照里 `supermode.data_source == "cdp"` 时，这里按
    `AdbService` 造一个 `core.cdp.Cdp`（S7.8）：取题先读 DOM，读不到 Session
    自己回退 OCR。显式传 `cdp` 优先，测试与诊断脚本用它注入桩。

    `essay_answerer`（S22）：简答题的文本答案来源（`question -> 一段话`）。
    只有内置浏览器那条能给文字，外部 AI 窗口只能 OCR 出选项字母，所以不传
    就等于“这一轮不刷简答题”——`Session` 会在起跑时把这件事告诉编排。

    S8 起手机掉线不再当场算失败：Session 拿同一个 `adb` 现造 `Reconnector`，
    等它回来（上限取 `config.reconnect_timeout_min`），回来先重建上面这个
    `cdp` 再继续当前题——这里不用额外传参。
    """
    if device is None:
        device = Device(adb, hooks, lock=lock)
    if shot_saver is None and workspace is not None:
        shot_saver = workspace.save_shot
    if cdp is None and (getattr(config, "supermode", None) or {}).get(
            "data_source") == "cdp":
        # 包名交下去认领 WebView socket：手机上可能同时挂着别的 App 的调试口
        # （2026-12-03 真机是 NGA 客户端），按包名认 pid 才不会连错页面
        super_cfg = getattr(config, "supermode", None) or {}
        cdp = cdp_module.Cdp(adb=adb, hooks=hooks,
                             package=super_cfg.get("package"))
    flow = flow_factory(device) if flow_factory is not None else None
    return Session(
        adb, config, hooks,
        device=device,
        answerer=answerer,
        clock=clock,
        waiter=waiter,
        stop_event=stop_event,
        exporter=workspace.exporter if workspace is not None else None,
        shot_saver=shot_saver,
        ready=ready,
        run_dir=workspace.run_dir if workspace is not None else None,
        shot_dir=workspace.shot_dir if workspace is not None else None,
        flow=flow,
        cdp=cdp,
        essay_answerer=essay_answerer,
    )
