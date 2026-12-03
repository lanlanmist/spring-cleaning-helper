# -*- coding: utf-8 -*-
"""内置浏览器（S6b）：QML 里的 `WebEngineView` 与 Python 之间的桥。

三条硬约束，全部来自本机探针（`_build/qml_engine_probe.py`，结论写进 §4）：

1. `QtWebEngineQuick.initialize()` 必须在 `QGuiApplication` 之前调用，否则
   页面起不来（`ui/app.py` 里做）；
2. **QML 里声明的 `function` 不能用 `QMetaObject.invokeMethod` 调** ——
   PySide 传 `Q_ARG(int/str)` 会直接原生崩（进程死在这行，Python 侧
   `try/except` 拦不住）。所以只走**属性通道**：写 `evalTag` / `evalScript`
   两个属性，QML 的 `onEvalScriptChanged` 里抓 JS，再把结果用
   `evalFinished(tag, value)` 信号发回来；
3. **页面创建后不能换 profile**（同样会原生崩），profile 一律在 QML 里声明。

线程模型：自动化跑在普通 Python 线程（`ui/automation_model.py` 的
`qt-automation`），而 `runJavaScript` 只能在 GUI 线程执行。`call()` 因此是
"阻塞的跨线程调用"——把请求转成信号排队到 GUI 线程，用 `threading.Event`
等结果。实测一次往返 0.3~1.7ms，对 300ms 的轮询间隔没有影响。

`evaluator` 是给测试的注入口：传一个 `evaluator(script) -> 原始值` 的可调用
对象，就能在没有 WebEngine 的机器上测全部逻辑（探针解析、站点切换、落盘）。
"""

import os
import threading
import time

from PySide6.QtCore import Property, QObject, QThread, Qt, Signal, Slot

import config
from core.answer import pagejs
from core.answer.sites import normalize_sites, pick_site
from core.answer.wait import Probe
from ui import settings

# JS 往返的默认上限：正常 1~2ms，2s 已经是很宽松的"页面卡死"判据
CALL_TIMEOUT_S = 2.0

# 发送后再等这么久才回头看输入框：清空输入框是前端本地动作，1.2s 很宽松
SEND_VERIFY_S = 1.2

# 灌字与点发送必须分成两次 JS 调用：站点（React）要趁中间这一拍往返重渲染，
# 否则发送键还没挂上去 / onClick 闭包读到的还是空文本（豆包真机 2026-11-27）。
# 两头都可能还在渲染，所以各自短重试几次，不靠一个固定 sleep 猜。
FILL_TRIES = 8
FILL_RETRY_S = 0.5
PRESS_TRIES = 8
PRESS_POLL_S = 0.25
# 灌完字到点发送之间空一拍：豆包是在输入框有字之后才把发送键挂上去的
PRESS_SETTLE_S = 0.2
# “点了但字还在”时整套重来的轮数：页面刚载入时按钮已存在但事件还没绑好，
# 真机上见过点一次没反应、第二次才真的发出去（2026-11-27）
SEND_ROUNDS = 3

# params.json 里记住上次站点的键
PARAM_SITE = "ai_site"
PARAM_HIDDEN = "browser_hidden_during_run"
DEFAULT_HIDDEN = True

# 登录态落盘位置（§4：%LOCALAPPDATA%\CleanHelper\webprofile）。不放
# `config.BASE_DIR`：程序可能装在 Program Files，那里不可写，而 cookie 是
# 用户数据，本来就该在用户目录下。
PROFILE_VENDOR = "CleanHelper"
PROFILE_SUBDIR = "webprofile"


def profile_paths():
    """→ (profile 目录, cache 目录)，两个绝对路径。

    取不到 LOCALAPPDATA（非 Windows）就退到用户主目录，反正只是个落盘位置。
    """
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    root = os.path.join(base, PROFILE_VENDOR, PROFILE_SUBDIR)
    return root, os.path.join(root, "cache")


class BrowserUnavailable(RuntimeError):
    """内置浏览器没起来 / JS 超时。调用方按"读不到"处理，不要往下猜。"""


class BrowserModel(QObject):
    """当前站点、页面状态与 JS 执行通道。

    QML 侧用到的名字：`Browser.sites` / `siteId` / `siteName` / `url` /
    `ready` / `status` / `loading`，槽 `selectSite(id)` / `reload()` /
    `attachView(view)` / `onLoadState(ok, title)`。
    """

    siteChanged = Signal()
    readyChanged = Signal()
    statusChanged = Signal()
    loadingChanged = Signal()
    hiddenChanged = Signal()

    # 工作线程 → GUI 线程的 JS 执行请求（AutoConnection 跨线程会转成队列）
    _evalRequested = Signal(int, str)

    def __init__(self, params_path=None, log=None, evaluator=None,
                 timeout_s=CALL_TIMEOUT_S, pause=None, parent=None):
        super().__init__(parent)
        self._params_path = params_path or config.PARAMS_FILE
        self._log = log or (lambda text: None)
        self._evaluator = evaluator
        self._timeout = timeout_s
        # 发送后校验前的短暂等待；测试注入 `lambda s: None` 免得真等
        self._pause = pause or time.sleep

        self._sites, self._site_errors = normalize_sites(
            settings.read_params(self._params_path).get("ai_sites"))
        for message in self._site_errors:
            self._log("站点适配器被忽略：%s" % message)
        self._site = pick_site(self._sites, self._saved_site())

        self._view = None
        self._ready = False
        self._loading = False
        # “自动化期间隐藏”：由接线层（S6b-2）调 setHidden，QML 只读
        self._hidden = False
        self._status = "内置浏览器尚未启动" if evaluator is None else "（测试注入）"
        self._seq = 0
        self._pending = {}
        self._lock = threading.Lock()

        self._evalRequested.connect(self._run_on_gui, Qt.QueuedConnection)

    # ------------------------------------------------------------------
    # 站点
    # ------------------------------------------------------------------
    def _saved_site(self):
        value = settings.read_params(self._params_path).get(PARAM_SITE)
        return value if isinstance(value, str) and value else None

    def _get_sites(self):
        """站点列表给 QML 画按钮用：`adapted` 决定画在“已适配”那行还是另一行。"""
        return [{"id": s["id"], "name": s["name"], "url": s["url"],
                 "adapted": bool(s.get("adapted"))}
                for s in self._sites]

    sites = Property(list, _get_sites, constant=True)

    def _get_site_id(self):
        return self._site["id"] if self._site else ""

    siteId = Property(str, _get_site_id, notify=siteChanged)

    def _get_site_name(self):
        return self._site["name"] if self._site else ""

    siteName = Property(str, _get_site_name, notify=siteChanged)

    def _get_url(self):
        return self._site["url"] if self._site else ""

    url = Property(str, _get_url, notify=siteChanged)

    def site(self):
        """当前站点适配器（含 input/send/assistant/stop 四组选择器）。"""
        return self._site

    @Slot(str)
    def selectSite(self, site_id):
        """切站：只改指针与记住的 id，真正的导航由 QML 绑定的 `url` 完成。"""
        site = pick_site(self._sites, site_id)
        if site is None:
            self._log("没有可用的 AI 站点。")
            return
        if self._site and site["id"] == self._site["id"]:
            return
        self._site = site
        error = settings.write_params(self._params_path, {PARAM_SITE: site["id"]})
        if error:
            self._log("记住站点失败：%s" % error)
        self.siteChanged.emit()
        self._set_status("已切换到 %s，页面载入中…" % site["name"])
        self._log("内置浏览器切到 %s：%s" % (site["name"], site["url"]))

    @Slot()
    def reload(self):
        if self._view is None:
            self._log("内置浏览器尚未就绪，无法刷新。")
            return
        self._evalRequested.emit(0, "location.reload()")

    # ------------------------------------------------------------------
    # 与 QML 的连接
    # ------------------------------------------------------------------
    @Slot(QObject)
    def attachView(self, view):
        """QML 的 `WebEngineView` 建好后交过来（Component.onCompleted）。"""
        if view is None:
            return
        self._view = view
        try:
            view.evalFinished.connect(self._on_eval_finished)
            view.loadStateChanged.connect(self._on_load_state)
        except AttributeError as e:                  # QML 改了信号名
            self._log("内置浏览器信号接不上：%s" % e)
            return
        self._set_ready(True)
        self._set_status("正在载入 %s…" % (self._site_name() or "站点"))
        self._log("内置浏览器视图已挂接：%s" % (self._site_name() or "（未选站）"))

    @Slot()
    def detach(self):
        """QML 页面销毁时摘掉引用（否则留下一个指向已删对象的指针）。"""
        self._view = None
        self._set_ready(False)

    @Slot(bool, str)
    def _on_load_state(self, ok, title):
        self._loading = False
        self.loadingChanged.emit()
        if ok:
            self._set_status("已载入：%s" % (title or self._site_name()))
        else:
            self._set_status("页面载入失败，检查网络或站点地址")

    @Slot(bool)
    def notifyLoading(self, flag):
        if bool(flag) == self._loading:
            return
        self._loading = bool(flag)
        self.loadingChanged.emit()

    # ------------------------------------------------------------------
    # 执行 JS
    # ------------------------------------------------------------------
    def call(self, script, timeout=None):
        """在 GUI 线程跑一段 JS 并拿到原始返回值。

        不可用或超时抛 `BrowserUnavailable`——调用方按"读不到"处理，
        绝不能当成"页面稳定了"。
        """
        if self._evaluator is not None:
            return self._evaluator(script)
        if self._view is None:
            raise BrowserUnavailable("内置浏览器尚未就绪")
        if QThread.currentThread() is self.thread():
            # GUI 线程调用会死锁（等自己的事件循环）；这类调用本身也用不上，
            # 直接报错，免得踩坑后发现是"偶发卡住"
            raise BrowserUnavailable("不能在 GUI 线程同步执行 JS")

        timeout = self._timeout if timeout is None else timeout
        with self._lock:
            self._seq += 1
            tag = self._seq
            slot = {"event": threading.Event(), "value": None}
            self._pending[tag] = slot
        self._evalRequested.emit(tag, script)
        if not slot["event"].wait(timeout):
            with self._lock:
                self._pending.pop(tag, None)
            raise BrowserUnavailable("JS 执行超时（%.1fs）" % timeout)
        return slot["value"]

    @Slot(int, str)
    def _run_on_gui(self, tag, script):
        """GUI 线程侧：写两个属性，剩下交给 QML。"""
        view = self._view
        if view is None:
            self._on_eval_finished(tag, None)
            return
        view.setProperty("evalTag", tag)
        view.setProperty("evalScript", script)

    @Slot(int, object)
    def _on_eval_finished(self, tag, value):
        with self._lock:
            slot = self._pending.pop(tag, None)
        if slot is None:
            return                                   # 超时的迟到回包，丢掉
        slot["value"] = value
        slot["event"].set()

    # ------------------------------------------------------------------
    # 高层动作（自动化用这三个）
    # ------------------------------------------------------------------
    def probe(self):
        """取一次页面状态 → `wait.Probe`；读不到时按"仍在生成"处理。"""
        site = self.site()
        if site is None:
            return Probe(has_stop=True, text="", send_enabled=False)
        try:
            raw = self.call(pagejs.probe_js(site))
        except BrowserUnavailable as e:
            self._log("内置浏览器读取失败：%s" % e)
            return Probe(has_stop=True, text="", send_enabled=False)
        data = pagejs.parse_probe(raw)
        if data is None:
            # JS 回值不是预期的 JSON（页面导航中/被拦截）→ 当作还在生成
            return Probe(has_stop=True, text="", send_enabled=False)
        return Probe(has_stop=data["stop"], text=pagejs.clean_reply(data["text"]),
                     send_enabled=data["send"], count=data["count"],
                     msg_id=data["id"])

    def send_text(self, text):
        """灌文本并发送；返回 pagejs 的回值，失败返回空串或 `no-*`。

        分四步，每一步都有真机依据：

        1. `fill_js` 只灌字，页面刚载入时输入框可能还没渲染，重试几次；
        2. 空一拍再 `press_js` —— 豆包在输入框为空时不渲染发送键，灌字与点击
           挤在同一帧里则 React 还没重渲染，点了等于没点；
        3. 点完回头看输入框：`clicked` 只说明**点到了按钮**——Kimi 未登录时
           点发送只弹登录面板（字原封不动），豆包页面刚载入时也见过“按钮在、
           事件还没绑好”的情况，回值同样是 clicked；
        4. 字还在就整套重来（最多 `SEND_ROUNDS` 轮），都不成才报 `no-send`，
           让上层跳过本题而不是白等。
        """
        site = self.site()
        if site is None:
            return ""
        try:
            for round_index in range(1, SEND_ROUNDS + 1):
                filled = self._call_until(
                    pagejs.fill_js(site, text), FILL_TRIES, FILL_RETRY_S,
                    lambda value: value == pagejs.FILLED)
                if filled != pagejs.FILLED:
                    self._log("内置浏览器没能发出题目：%s"
                              % pagejs.describe(filled))
                    return filled
                self._pause(PRESS_SETTLE_S)
                result = self._call_until(
                    pagejs.press_js(site), PRESS_TRIES, PRESS_POLL_S,
                    pagejs.send_ok)
                if not pagejs.send_ok(result):
                    self._log("内置浏览器没能发出题目：%s"
                              % pagejs.describe(result))
                    return result if isinstance(result, str) else ""
                if not self._input_has_text(site):
                    self._log("题目已通过内置浏览器发送（%s）。"
                              % pagejs.describe(result))
                    return result
                if round_index < SEND_ROUNDS:
                    self._log("点了发送但输入框里的字还在，再试一次（第 %d/%d 轮）…"
                              % (round_index + 1, SEND_ROUNDS))
        except BrowserUnavailable as e:
            self._log("内置浏览器发送失败：%s" % e)
            return ""
        self._log("内置浏览器没能发出题目：%s（输入框里的字没被收走，"
                  "多半是登录态失效，请到“AI 网页”页登录后再试）"
                  % pagejs.describe(pagejs.NO_SEND))
        return pagejs.NO_SEND

    def _call_until(self, script, tries, interval, accept):
        """反复跑同一条脚本，直到 `accept(回值)` 为真或次数用完；返回最后一次回值。

        `BrowserUnavailable` 直接向上抛：那是“浏览器没了”，重试也不会好转，
        由 `send_text` 统一记一条日志后返回空串。
        """
        value = ""
        for index in range(max(1, int(tries))):
            value = self.call(script)
            if not isinstance(value, str):
                value = ""
            if accept(value):
                return value
            if index + 1 < tries:
                self._pause(interval)
        return value

    def _input_has_text(self, site):
        """发送后回头看输入框：返回「是否还留着文字」。

        读不到（浏览器不可用 / 输入框没了）一律按 False——宁可相信发出去了，
        也不要因为一次读数失败就白白跳过一道题。
        """
        self._pause(SEND_VERIFY_S)
        try:
            current = self.call(pagejs.input_text_js(site))
        except BrowserUnavailable as e:
            self._log("发送后读不到输入框（按已发送处理）：%s" % e)
            return False
        return isinstance(current, str) and bool(current.strip())

    def read_reply(self):
        """只读最后一条助手消息（发送前的空窗判断用）。"""
        site = self.site()
        if site is None:
            return ""
        try:
            raw = self.call(pagejs.read_js(site))
        except BrowserUnavailable:
            return ""
        return pagejs.clean_reply(raw if isinstance(raw, str) else "")

    # ------------------------------------------------------------------
    # 属性
    # ------------------------------------------------------------------
    def _get_ready(self):
        return self._ready

    ready = Property(bool, _get_ready, notify=readyChanged)

    def _get_loading(self):
        return self._loading

    loading = Property(bool, _get_loading, notify=loadingChanged)

    def _get_status(self):
        return self._status

    status = Property(str, _get_status, notify=statusChanged)

    def hidden_during_run(self):
        """自动化运行期间是否藏起浏览器（params.json 的开关）。"""
        value = settings.read_params(self._params_path).get(
            PARAM_HIDDEN, DEFAULT_HIDDEN)
        return bool(value)

    def _get_hidden(self):
        return self._hidden

    hidden = Property(bool, _get_hidden, notify=hiddenChanged)

    @Slot(bool)
    def setHidden(self, flag):
        """把浏览器画面藏起来（页面与 JS 上下文不动）。"""
        if bool(flag) == self._hidden:
            return
        self._hidden = bool(flag)
        self.hiddenChanged.emit()
        self._log("内置浏览器已%s（页面与登录态保持）。"
                  % ("隐藏" if self._hidden else "显示"))

    def profile_dir(self):
        """登录态落盘目录（日志与验收时核对文件真的生成了）。"""
        return profile_paths()[0]

    def _site_name(self):
        return self._site["name"] if self._site else ""

    def _set_ready(self, flag):
        if bool(flag) == self._ready:
            return
        self._ready = bool(flag)
        self.readyChanged.emit()

    def _set_status(self, text):
        if text == self._status:
            return
        self._status = text
        self.statusChanged.emit()
