# -*- coding: utf-8 -*-
"""自动化运行模型（V4 S5.5）：答题页的"标定 + 启动 / 停止 + 计数"。

Tk 时代这些散在 `ocr_app.py` 与 `calibration.py` 里，Qt 侧收成一个 QObject：

- **标定**：调 `ui/capture.py` 的全屏覆盖层，结果按步骤存进本对象
  （AI 页面 ROI / 输入框 / 发送键 / 滚轮位置）。与 Tk 一样只在运行期有效，
  不写 params.json——AI 窗口的位置每次开机都可能变。
- **启动**：主线程采集参数快照（`RunConfig`）并建任务目录，工作线程
  跑 `core.session.Session`；`Session` 的四个回调经信号转回 GUI 线程，
  属性与日志一律不在工作线程里改。
- **停止**：只置 `stop_event`，`running` 由工作线程 `finally` 发的信号复位。
  这一点与 Tk 版一致：线程还在跑时界面若判为"已停止"，会放行第二次启动。

`runner` 与 `ready` 是给测试的注入口：`runner` 顶替整段 Session 运行，
`ready` 顶替 OCR 预热闸门。

S6b 起多了一个维度：**答案来源**（`params.ai_mode`）。

- `browser`（默认）：题目发给内置浏览器（`core/answer/source.py`），
  不需要标定外部窗口，只要 `Browser.ready`；运行期间按
  `browser_hidden_during_run` 把浏览器画面藏起来（页面与登录态不动）。
- `window`：Tk 时代的外部 AI 窗口 + 剪贴板 + OCR，仍需三项标定与滚动位。

模式在 `start()` 里定格到 `self._run_mode`，工作线程不再回头看模型（与参数
快照同口径）。

S7.5 起多了一层**超能模式**（`params.supermode` 段）：从首页按步骤链自己
走进答题页，取题可选 CDP。本对象只负责把该段翻成页面能直接绑定的文案与
状态（`supermodeEnabled` / `supermodeText` / `supermodeHint`），编排本身在
`core/supermode.py`，参数真相仍在 `ParamsModel`。

S7.6 起编排真的接上了：`start()` 在参数快照里带上整段，启用时把
`_make_flow` 交给 `build_session`——由它把**同一个** `Device` 交给
`Spine`，于是“预览、答题、走链”共用一台手机。工作线程只读快照，不回头
读 ParamsModel（与 `RunConfig` 其余字段同一口径）。
"""

import threading

from PySide6.QtCore import Property, QObject, Signal, Slot

import config
from app_state import (STATE_GROUP_END, STATE_PAUSED_OFFLINE, STATE_QUESTION,
                       STATE_RECONNECTING, STATE_RESULT, STATE_SUBMITTED,
                       STATE_UNKNOWN, RunConfig)
from core.aibridge import AiAnswerSource, AiBridge
from core.answer.source import BrowserAnswerSource, EssayAnswerSource
from core.app import RunWorkspace, build_session
from core.flow import SupermodeFlow
from core.hooks import LogHooks, SessionHooks
from core import ocr as ocr_pool
from core.spine import Spine
from core import supermode as sm

# 答案来源。默认内置浏览器：不需要标定，外部门窗那条只是留给没有 WebEngine 的机器
MODE_BROWSER = "browser"
MODE_WINDOW = "window"
MODES = (MODE_BROWSER, MODE_WINDOW)
DEFAULT_MODE = MODE_BROWSER

# 标定步骤：键名同时是 `_pick` 里的字段名后缀
STEPS = ("page", "input", "send", "scroll")
STEP_LABELS = {
    "page": "AI 页面区",
    "input": "AI 输入框",
    "send": "AI 发送键",
    "scroll": "滚动位置",
}
STEP_HINTS = {
    "page": "框选整个外部 AI 对话页面（含题目气泡与回答区域）",
    "input": "点击外部 AI 的输入框",
    "send": "点击外部 AI 的发送键",
    "scroll": "点击 AI 对话区中执行滚轮滚动的位置",
}
# 页面上那枚状态胶囊的文字；与 core.state 的状态常量一一对应
STATE_LABELS = {
    STATE_QUESTION: "答题中",
    STATE_SUBMITTED: "等待判分",
    STATE_RESULT: "已判分",
    STATE_GROUP_END: "组结束",
    # 断线自愈（S8）：等设备回来期间不说“待机”，也不说“已停止”
    STATE_PAUSED_OFFLINE: "设备离线，已暂停",
    STATE_RECONNECTING: "设备离线，正在重连",
    STATE_UNKNOWN: "待机",
}

# 超能模式的边界提示：只认选择题。简答/填空的页面结构不同，硬走会把
# “找不到选项”当成读题失败重试，最后撞失败上限停下——不如一开始就说清。
SUPERMODE_HINT = "超能模式仅支持选择题，不支持简答题（如「风险传导」会被跳过）。"
SUPERMODE_IDLE_TEXT = "超能模式未启用"


class AutomationHooks(SessionHooks):
    """Session 的四个回调 → AutomationModel（全部经信号回 GUI 线程）。"""

    def __init__(self, model):
        self.model = model

    def on_log(self, message):
        self.model._note(message)

    def on_stats(self, stats):
        self.model._stats.update(stats)      # 工作线程内自读，供截图命名
        self.model._statsRequested.emit(int(stats.get("answered", 0)))
        # 断线自愈（S8）：重连次数另行上报，状态胶囊显示“正在重连 (n)”
        self.model._reconnectRequested.emit(int(stats.get("reconnect", 0)))

    def on_state(self, state, prev):
        self.model._stateRequested.emit(str(state))


class AutomationModel(QObject):
    """答题页的运行控制与外部 AI 标定。"""

    runningChanged = Signal()
    answeredChanged = Signal()
    stateTextChanged = Signal()
    calibrationChanged = Signal()
    modeChanged = Signal()
    supermodeChanged = Signal()
    packageProbeChanged = Signal()

    # 工作线程 → GUI 线程
    _noteRequested = Signal(str)
    _statsRequested = Signal(int)
    _reconnectRequested = Signal(int)
    _stateRequested = Signal(str)
    _packageProbe = Signal(str, str)     # (前台包名, 错误描述)
    _finished = Signal()

    def __init__(self, params=None, devices=None, capture=None, log=None,
                 adb=None, ready=None, runner=None, browser=None, parent=None):
        super().__init__(parent)
        self._params = params
        self._devices = devices
        self._log = log or (lambda text: None)
        self._adb = adb
        self._ready = ready
        self._runner = runner
        self._browser = browser
        # 本次运行是不是我们自己把浏览器藏起来的；不是就不去动它
        self._hid_browser = False
        self._run_mode = DEFAULT_MODE

        self._running = False
        self._answered = 0
        self._reconnect = 0          # 断线自愈：已经重连几次（界面显示 (n)）
        self._state = STATE_UNKNOWN
        self._stop = threading.Event()
        self._worker = None
        self._session = None
        self._stats = {"answered": 0}

        # 标定结果（屏幕物理像素，仅内存）
        self._roi = None
        self._input = None
        self._send = None
        self._scroll = None
        self._queue = []
        self._pending = None
        # 前台包名探测（S10）：同一时刻只跑一次，结果转回 GUI 线程再落参数
        self._package_busy = False
        self._package_text = ""

        self._capture = capture
        if capture is not None:
            capture.regionPicked.connect(self._on_region)
            capture.pointPicked.connect(self._on_point)
            capture.cancelled.connect(self._on_cancel)
            capture.note.connect(self._note)

        self._noteRequested.connect(self._on_note)
        self._statsRequested.connect(self._on_stats)
        self._reconnectRequested.connect(self._on_reconnect)
        self._stateRequested.connect(self._on_state)
        self._packageProbe.connect(self._on_package_probe)
        self._finished.connect(self._on_finished)
        # 设置页改 AI 模式时刷新答题页的提示（Params 模型是真相，这里只转发）
        if params is not None and hasattr(params, "aiModeChanged"):
            params.aiModeChanged.connect(self.modeChanged)
        # 超能模式同上：页面只挂 Automation.supermodeChanged 一个信号
        if params is not None and hasattr(params, "supermodeChanged"):
            params.supermodeChanged.connect(self.supermodeChanged)

    # ------------------------------------------------------------------
    # 属性
    # ------------------------------------------------------------------
    def _get_running(self):
        return self._running

    running = Property(bool, _get_running, notify=runningChanged)

    def _get_answered(self):
        return self._answered

    answered = Property(int, _get_answered, notify=answeredChanged)

    def _get_state_text(self):
        text = STATE_LABELS.get(self._state, "待机")
        if self._state == STATE_RECONNECTING and self._reconnect:
            return "%s (%d)" % (text, self._reconnect)
        return text

    stateText = Property(str, _get_state_text, notify=stateTextChanged)

    def _get_mode(self):
        """当前 AI 模式；认不出（手改的值）按内置浏览器处理。"""
        value = getattr(self._params, "aiMode", DEFAULT_MODE) \
            if self._params is not None else DEFAULT_MODE
        text = str(value or "").strip().lower()
        return text if text in MODES else DEFAULT_MODE

    mode = Property(str, _get_mode, notify=modeChanged)

    # ---- 超能模式（S7.5）：段住在 Params，这里只翻译成页面文案 --------------
    def _get_supermode_enabled(self):
        if self._params is None:
            return False
        return bool(getattr(self._params, "supermodeEnabled", False))

    supermodeEnabled = Property(bool, _get_supermode_enabled,
                                notify=supermodeChanged)

    def _get_supermode_text(self):
        """卡片右上角的状态字：启用时报步数与取题通道。"""
        if not self.supermodeEnabled:
            return SUPERMODE_IDLE_TEXT
        words = sm.step_words(getattr(self._params, "_supermode", None))
        source = "CDP" if self._params.supermodeUseCdp else "OCR"
        return "已启用：%d 步 · %s" % (len(words), source)

    supermodeText = Property(str, _get_supermode_text, notify=supermodeChanged)

    def _get_supermode_hint(self):
        if not self.supermodeEnabled:
            return SUPERMODE_HINT
        words = sm.step_words(getattr(self._params, "_supermode", None))
        return SUPERMODE_HINT + "启用后的进入顺序：" + " → ".join(words) + "。"

    supermodeHint = Property(str, _get_supermode_hint, notify=supermodeChanged)

    # ---- 前台包名（S10）：超能模式第一行的「获取当前前台」----
    def _get_package_text(self):
        return self._package_text

    packageProbeText = Property(str, _get_package_text,
                                notify=packageProbeChanged)

    @Slot()
    def detectPackage(self):
        """读一次当前前台应用的包名，成功就写回 `params.supermode.package`。

        上一次还没回来就不再起第二条；adb 要几百毫秒，放工作线程，结果经
        `_packageProbe` 回 GUI 线程再改属性与参数（与设备模型同一口径）。
        """
        if self._package_busy:
            return
        if not self._connected():
            self._set_package_text("请先连接设备")
            return
        self._package_busy = True
        self._set_package_text("正在读取前台包名…")
        threading.Thread(target=self._probe_package, name="qt-foreground",
                         daemon=True).start()

    def _probe_package(self):
        try:
            adb = self._service()
            if adb is None:
                raise RuntimeError("还没有可用的 adb 实例")
            package = adb.foreground_package()
        except Exception as e:                      # noqa: BLE001 —— 线程里兜住
            self._packageProbe.emit("", str(e))
            return
        self._packageProbe.emit(package or "", "")

    @Slot(str, str)
    def _on_package_probe(self, package, error):
        self._package_busy = False
        if error:
            self._set_package_text("读取失败：%s" % error)
            self._note("读取前台包名失败：%s" % error)
            return
        if not package:
            self._set_package_text("没读到前台包名，请把要答的 App 切到前台再试")
            return
        if self._params is not None and hasattr(self._params, "supermodePackage"):
            self._params.supermodePackage = package
        self._set_package_text("已取到：%s" % package)
        self._note("超能模式：前台包名已设为 %s。" % package)

    def _set_package_text(self, text):
        if text == self._package_text:
            return
        self._package_text = text
        self.packageProbeChanged.emit()

    def _browser_ready(self):
        """内置浏览器是否已挂上页面（`Browser.ready`）。"""
        if self._browser is None:
            return False
        try:
            return bool(getattr(self._browser, "ready", False))
        except Exception:                      # noqa: BLE001 —— 外部对象不可靠
            return False

    def _has(self, value):
        return value is not None

    hasPage = Property(bool, lambda self: self._has(self._roi),
                       notify=calibrationChanged)
    hasInput = Property(bool, lambda self: self._has(self._input),
                        notify=calibrationChanged)
    hasSend = Property(bool, lambda self: self._has(self._send),
                       notify=calibrationChanged)
    hasScroll = Property(bool, lambda self: self._has(self._scroll),
                         notify=calibrationChanged)

    def _get_calibrated(self):
        """三项必需标定是否齐（启动的前置条件）。"""
        return self._has(self._roi) and self._has(self._input) \
            and self._has(self._send)

    calibrated = Property(bool, _get_calibrated, notify=calibrationChanged)

    def _get_calibration_text(self):
        def mark(value):
            return "已标定" if value is not None else "未标定"
        return " · ".join("%s %s" % (STEP_LABELS[step], mark(self._pick(step)))
                          for step in STEPS)

    calibrationText = Property(str, _get_calibration_text,
                               notify=calibrationChanged)

    def _get_scroll_pos(self):
        return list(self._scroll) if self._scroll else []

    scrollPos = Property(list, _get_scroll_pos, notify=calibrationChanged)

    def _get_page_roi(self):
        return list(self._roi) if self._roi else []

    pageRoi = Property(list, _get_page_roi, notify=calibrationChanged)

    def _pick(self, step):
        return {"page": self._roi, "input": self._input,
                "send": self._send, "scroll": self._scroll}[step]

    def _store(self, step, value):
        if step == "page":
            self._roi = value
        elif step == "input":
            self._input = value
        elif step == "send":
            self._send = value
        elif step == "scroll":
            self._scroll = value

    # ------------------------------------------------------------------
    # 标定
    # ------------------------------------------------------------------
    @Slot()
    def calibratePage(self):
        self._start_steps(["page"])

    @Slot()
    def calibrateInput(self):
        self._start_steps(["input"])

    @Slot()
    def calibrateSend(self):
        self._start_steps(["send"])

    @Slot()
    def calibrateScroll(self):
        self._start_steps(["scroll"])

    @Slot()
    def calibrateAll(self):
        """一键标定：页面 → 输入框 → 发送键；勾了自动滚动再加滚动位置。"""
        steps = ["page", "input", "send"]
        if self._auto_scroll():
            steps.append("scroll")
        self._note("一键标定开始：" + " → ".join(STEP_LABELS[s] for s in steps))
        self._start_steps(steps)

    @Slot()
    def cancelCalibration(self):
        if self._capture is not None:
            self._capture.cancel()
        else:
            self._on_cancel()

    def _start_steps(self, steps):
        if self._capture is None:
            self._note("框选器不可用（QML 覆盖层未载入），无法标定。")
            return
        if self._running:
            self._note("任务运行中不能标定，请先停止。")
            return
        self._queue = list(steps)
        self._advance()

    def _advance(self):
        if not self._queue:
            self._pending = None
            if self.calibrated:
                self._note("标定完成：%s" % self.calibrationText)
            return
        step = self._queue.pop(0)
        self._pending = step
        hint = STEP_HINTS[step]
        if step == "page":
            self._capture.beginRegion(hint)
        else:
            self._capture.beginPoint(hint)

    @Slot(object)
    def _on_region(self, rect):
        if self._pending != "page":
            return
        self._pending = None
        self._roi = tuple(int(v) for v in rect)
        self._note("AI 页面区已标定：%s" % (self._roi,))
        self.calibrationChanged.emit()
        self._advance()

    @Slot(object)
    def _on_point(self, pos):
        step = self._pending
        if step is None or step == "page":
            return
        self._pending = None
        self._store(step, (int(pos[0]), int(pos[1])))
        self._note("%s已标定：%s" % (STEP_LABELS[step], self._pick(step)))
        self.calibrationChanged.emit()
        self._advance()

    @Slot()
    def _on_cancel(self):
        if self._pending is None and not self._queue:
            return
        self._queue = []
        self._pending = None
        self._note("标定已取消。")

    # ------------------------------------------------------------------
    # 启动与停止
    # ------------------------------------------------------------------
    @Slot()
    def start(self):
        """启动一次全自动任务；前置条件不满足就只记一条日志。"""
        if self._worker is not None and self._worker.is_alive():
            self._note("上一轮任务尚未完全退出，请稍候再启动。")
            return
        if not self._connected():
            self._note("请先连接 adb 设备。")
            return
        mode = self.mode
        if mode == MODE_BROWSER:
            if not self._browser_ready():
                self._note("内置浏览器尚未就绪，请先到“AI 网页”页等页面载入完成。")
                return
        else:
            if not self.calibrated:
                self._note("请先完成“外部 AI 窗口标定”的三项内容。")
                return
            if self._auto_scroll() and not self._scroll:
                self._note("已勾选“自动滚动到页末”，请先设定滚动位置，或取消勾选。")
                return

        cfg = self._snapshot()
        self._run_mode = mode
        self._note(">>> OCR 引擎：%s" % ocr_pool.engine_name())
        self._note(">>> 答案来源：%s"
                   % ("内置浏览器" if mode == MODE_BROWSER else "外部 AI 窗口"))
        # 超能模式的编排在 S7.6 接进 Session；现在至少让日志能对上“这一轮是怎么配的”
        if self.supermodeEnabled:
            self._note(">>> 超能模式" + self.supermodeText)
        self._cfg = cfg
        self._stop = threading.Event()
        self._stats = {"answered": 0}
        self._answered = 0
        self._reconnect = 0
        self.answeredChanged.emit()
        self._workspace = RunWorkspace.open(config.SHOT_DIR, cfg, self._note)
        self._set_running(True)
        self._apply_hidden(True)
        self._worker = threading.Thread(target=self._work, name="qt-automation",
                                        daemon=True)
        self._worker.start()
        self._note(">>> 自动化任务已启动。")

    @Slot(str)
    def stopWith(self, source):
        """只发停止信号；`running` 由工作线程的收尾信号复位。

        入口只有两个，都在本窗口内：`Main.qml` 的 Esc 传「窗口内 Esc」，
        答题页按钮传「紧急停止按钮」；关窗退出另传「关闭程序」。S21 去掉
        了全局 Esc 钩子（在别的程序里按 Esc 也会把答题停掉），也不再留
        无参 `stop()`——来源必须写清：2026-12-04 那次「只答了 10 题就
        结束」，日志里只有一句“收到停止指令”，只能靠逐项排除才认出来。
        """
        if self._running:
            self._note("收到停止指令（%s），正在安全退出…"
                       % (source or "未知入口"))
        self._stop.set()

    def _fatal_stop(self, message):
        """答案来源说“再试也没用”（比如题发不出去）：记一条原因后立刻停机。

        在**工作线程**里被调用，`_note` 会转成信号回主线程，`_stop` 是
        `threading.Event`，两者都不碰 QML 对象。少了这一条，同一题会按
        “读不到答案”被重发，直到撞上失败上限才停，界面上看就是“卡住”。
        """
        self._note(message)
        self._stop.set()

    def _set_running(self, flag):
        if bool(flag) == self._running:
            return
        self._running = bool(flag)
        self.runningChanged.emit()

    @Slot()
    def _on_finished(self):
        # 先还回浏览器（日志在 setHidden 里），再复位 running：
        # 否则界面上会出现“已结束但仍看不见浏览器”的一瞬
        self._apply_hidden(False)
        self._set_running(False)
        self._note("任务已结束。")

    def _apply_hidden(self, flag):
        """按 `browser_hidden_during_run` 藏 / 还浏览器。

        只负责“本次运行自己藏的那一次”还回去：用户在这次运行期间手动
        动过隐藏状态，也不会被本方法覆盖成反向。
        """
        browser = self._browser
        if browser is None:
            return
        if not flag:
            if not self._hid_browser:
                return
            self._hid_browser = False
            try:
                browser.setHidden(False)
            except Exception as e:                 # noqa: BLE001 —— 不拦收尾
                self._note("恢复浏览器显示失败：%s" % e)
            return
        if self._run_mode != MODE_BROWSER:
            return
        try:
            want = bool(browser.hidden_during_run())
        except Exception as e:                     # noqa: BLE001
            self._note("读取“运行期间隐藏浏览器”开关失败：%s" % e)
            return
        if not want:
            return
        try:
            browser.setHidden(True)
            self._hid_browser = True
        except Exception as e:                     # noqa: BLE001
            self._note("隐藏内置浏览器失败：%s" % e)

    # ------------------------------------------------------------------
    # 工作线程
    # ------------------------------------------------------------------
    def _work(self):
        """线程入口：真正跑 Session；`runner` 在本对象里顶替它（测试用）。"""
        target = self._runner if self._runner is not None else self._run
        try:
            target()
        finally:
            # 不管正常结束、出错还是刚起就退出，running 都由这里复位；
            # 上一层只能在收到这个信号后才放行下一次启动
            self._finished.emit()

    def _run(self):
        try:
            session = self._build_session()
            self._session = session
            session.run()
        except Exception as e:      # 组 Session 就失败（参数/标定异常）也要说一声
            self._note("任务异常终止：%s" % e)

    def _build_session(self):
        cfg = self._cfg
        hooks = AutomationHooks(self)
        workspace = self._workspace
        essay_answerer = None
        if self._run_mode == MODE_BROWSER:
            # 内置浏览器那条：不截图、不 OCR AI 窗口，只有发题 / 盯页面 / 读回复
            answerer = BrowserAnswerSource(
                self._browser, cfg, hooks=LogHooks(self._note),
                sleep=self._stop.wait, should_stop=self._stop.is_set,
                fatal=self._fatal_stop)
            # 简答题（S22）：同一个浏览器，答案要的是一段文字；外部 AI 窗口
            # 那条只有 OCR 选项字母，做不了简答，所以只在这里造
            essay_answerer = EssayAnswerSource(
                self._browser, cfg, hooks=LogHooks(self._note),
                sleep=self._stop.wait, should_stop=self._stop.is_set,
                fatal=self._fatal_stop)
        else:
            bridge = AiBridge(
                cfg,
                hooks=LogHooks(self._note),
                waiter=self._stop.wait,
                should_stop=self._stop.is_set,
                shot_saver=(workspace.ai_shot_saver(self._stats)
                            if workspace is not None else None))
            answerer = AiAnswerSource(
                bridge, cfg, roi=self._roi, input_pos=self._input,
                send_pos=self._send, scroll_pos=self._scroll, hooks=hooks)
        return build_session(
            self._service(), cfg, hooks, answerer=answerer,
            workspace=workspace, stop_event=self._stop,
            ready=self._wait_ocr_ready,
            flow_factory=(self._make_flow if cfg.supermode.get("enabled")
                          else None),
            essay_answerer=essay_answerer)

    def _make_flow(self, device):
        """超能模式的编排：把**同一个**设备交给 Spine，Session 那边只认动作。

        外壳不参与“怎么走、怎么挑卡”，只回答两个问题：挂不挂（`cfg.supermode`
        里的 `enabled`）与日志往哪儿写（`_note` 走信号回 GUI 线程）。
        """
        spine = Spine(device, hooks=LogHooks(self._note))
        return SupermodeFlow(spine, self._cfg.supermode)

    def _wait_ocr_ready(self):
        """等 OCR 预热；返回 False 表示不可用或被要求停止。"""
        if self._ready is not None:
            return bool(self._ready())
        if ocr_pool.is_ready():
            return True
        error = ocr_pool.error()
        if error is not None:
            self._note("OCR 引擎不可用，无法开始识别：%s" % error)
            return False
        self._note("OCR 引擎尚未预热完成，任务将在预热结束后自动开始…")
        while not self._stop.is_set():
            if ocr_pool.wait_ready(0.2):
                self._note("OCR 引擎已就绪，开始识别。")
                return True
            error = ocr_pool.error()
            if error is not None:
                self._note("OCR 引擎预热失败，无法继续：%s" % error)
                return False
        return False

    # ------------------------------------------------------------------
    # 现场
    # ------------------------------------------------------------------
    def _snapshot(self):
        """主线程采集参数快照（工作线程不再读模型）。"""
        p = self._params

        def number(name, default):
            value = getattr(p, name, default) if p is not None else default
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        def flag(name, default):
            value = getattr(p, name, default) if p is not None else default
            return bool(value)

        prompt = getattr(p, "prompt", "") if p is not None else ""
        essay_prompt = (getattr(p, "essayPrompt", "") if p is not None else "")
        supermode = {}
        if p is not None and hasattr(p, "supermode_config"):
            # 超能模式段：整段快照（工作线程不再回头读模型）
            supermode = dict(p.supermode_config() or {})
        return RunConfig(
            prompt=(prompt or "").strip(),
            essay_prompt=(essay_prompt or "").strip(),
            ai_wait_ms=number("aiWait", config.DEFAULT_AI_WAIT_MS),
            click_response_ms=number("clickResponse",
                                     config.DEFAULT_CLICK_RESPONSE_MS),
            step_ms=number("step", config.DEFAULT_STEP_MS),
            scroll_settle_ms=number("scrollSettle",
                                    config.DEFAULT_SCROLL_SETTLE_MS),
            question_limit=number("questionLimit",
                                  config.DEFAULT_QUESTION_LIMIT),
            # 断线自愈（S8）：设备掉线后最多等几分钟，超了才真停
            reconnect_timeout_min=number(
                "reconnectTimeout", config.DEFAULT_RECONNECT_TIMEOUT_MIN),
            save_records=flag("saveRecords", False),
            save_shots=flag("saveResultScreens", False),
            save_questions=flag("saveQuestionScreens", False),
            auto_scroll=flag("autoScroll", False),
            # 延时自动判定 + 答题上限开关（S10）
            delay_auto=flag("delayAuto", True),
            question_limit_enabled=flag("questionLimitEnabled", True),
            supermode=supermode,
        )

    def _auto_scroll(self):
        return bool(getattr(self._params, "autoScroll", False)) \
            if self._params is not None else False

    def _connected(self):
        devices = self._devices
        if devices is not None:
            return bool(getattr(devices, "connected", False))
        return bool(getattr(self._adb, "serial", None))

    def _service(self):
        """自动化与设备页共用同一个 AdbService（同一台手机、同一份 serial）。"""
        if self._adb is not None:
            return self._adb
        if self._devices is not None and hasattr(self._devices, "service"):
            self._adb = self._devices.service()
        return self._adb

    # ------------------------------------------------------------------
    # 回 GUI 线程
    # ------------------------------------------------------------------
    @Slot(str)
    def _on_note(self, text):
        self._log(text)

    @Slot(int)
    def _on_stats(self, answered):
        if int(answered) == self._answered:
            return
        self._answered = int(answered)
        self.answeredChanged.emit()

    @Slot(int)
    def _on_reconnect(self, count):
        """重连次数变了：状态胶囊跟着刷新（“正在重连 (n)”）。"""
        if int(count) == self._reconnect:
            return
        self._reconnect = int(count)
        self.stateTextChanged.emit()

    @Slot(str)
    def _on_state(self, state):
        if state == self._state:
            return
        self._state = state
        self.stateTextChanged.emit()

    def _note(self, text):
        """线程安全的日志口：主线程直接写，工作线程转成信号再写。"""
        self._noteRequested.emit(text)
