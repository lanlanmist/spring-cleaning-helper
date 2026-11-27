# -*- coding: utf-8 -*-
"""Qt 外壳引导（V4 S5.1 起，S5.4 加四页，S5.5 起接管自动化，S6b 加 AI 页）。

当前做九件事：

1. 初始化 WebEngine（必须在 `QGuiApplication` 之前）并起
   `QGuiApplication`（不是 QApplication：目前没有 QtWidgets 控件，
   QGuiApplication 更轻，冷启少一截）；
2. 建六个模型（`Params` / `Logs` / `Devices` / `Capture` / `Automation` /
   `Browser`）挂到根上下文，QML 五页只读它们、只调它们的槽——状态不在
   控件里，切页（Loader 销毁控件）也不会丢。`Automation` 拿到 `Browser`
   后，运行期间才能按开关藏页面、并把题目发给内置浏览器（S6b-2）；
3. 从 `ui/qml/Main.qml` 载入窗口——路径按 `__file__` 定位，PyInstaller
   onedir 打包后 QML 跟着 `ui/qml` 一起进包，S9 不用再改；
4. 把 `params.json` 的 `ui_theme` 归一化后注入 QML（`initialThemeKey`），
   由 `Main.qml` 写进 `Theme.current`——颜色本体只存在于 Theme.qml，
   Python 侧不抄一份色值；
5. 套窗口状态：`params.json` 的 `ui_window`（上次关在哪、多大）与
   `window_topmost`（Tk 时代就有的置顶键）；设置页的置顶开关改动时
   即时套上去；
6. 启动真机预览：`ui/preview_source.py` 的后台线程截帧 → QML 里
   `PreviewItem` 画；设备页连上哪台就把预览切到哪台；
7. 后台预热 OCR 模型（启动即加载，别让那 20~30 秒挤进第一题），
   并把全局 Esc 接到 `Automation.stop()`（keyboard 库可选，没有就只
   在窗口内生效）；
8. 退出时把几何与挂起的参数写回 `params.json`，与 Tk 的原子写同口径。

打印的 `[qt] QML 载入 …s` 是给 S5 的「冷启首帧 < 1.5s」验收留的数。
"""

import os
import sys
import threading
import time

from PySide6.QtCore import QCoreApplication, QObject, Qt, QUrl, Signal   # noqa: E402
from PySide6.QtGui import QGuiApplication, QWindow         # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType  # noqa: E402

import config                                              # noqa: E402
from ui import (automation_model, browser as browser_module,  # noqa: E402
                console, device_model, log_model, params_model,
                preview_source, settings, theme)
from ui import capture as capture_module                    # noqa: E402
from ui.preview_item import PreviewItem                     # noqa: E402

APP_TITLE = "大扫除小助手"
# QML 入口文件名；窗口默认尺寸写在 QML 里，与 ui/settings.py 的 DEFAULT_W/H 对齐
QML_MAIN = "Main.qml"

# 预览画布给 QML 用的类型。模块注册必须在 engine.load 之前——测试里直接
# 载 Main.qml 也吃这一行，所以放在模块级而不是在 run() 里。
qmlRegisterType(PreviewItem, "CleanHelper", 1, 0, "PreviewItem")


class ShellModels:
    """六个 QObject 模型的持有者。

    `setContextProperty` 不接管所有权：Python 侧必须自己留一份引用，
    否则模型被 GC 后 QML 里的 `Params` / `Logs` / `Devices` 就成了野指针。
    所以 `bind_models()` 把六者包在一个对象里交回调用方，由调用方活到退出。
    """

    __slots__ = ("params", "logs", "devices", "capture", "automation",
                 "browser")

    def __init__(self, params, logs, devices, capture, automation, browser=None):
        self.params = params
        self.logs = logs
        self.devices = devices
        self.capture = capture
        self.automation = automation
        self.browser = browser


def bind_models(engine, params_path=None, threaded=True, adb=None):
    """建六个模型并挂到 QML 根上下文（`Params` / `Logs` / `Devices` /
    `Capture` / `Automation` / `Browser`），再注入浏览器登录态的落盘路径。

    测试也走这里：`tests/test_qt_shell.py` 与 `tests/test_qt_pages.py` 都靠它
    拿到与真机同一套模型，否则页面 QML 里一句 `Params.xxx` 就是 ReferenceError。
    `threaded=False` 让 adb 在工作线程外同步跑（测试不想等 join）。

    `Capture` 此刻还没有覆盖层窗口（Main.qml 还没载入），`run()` 载入后
    再 `capture.attach(...)`；没有覆盖层时标定只报“不可用”，不会崩。

    `Browser` 的日志走 `LogRelay`：`probe()` / `send_text()` 在自动化线程里
    调用，而 `LogModel` 只能在 GUI 线程改。
    """
    logs = log_model.LogModel()
    params = params_model.ParamsModel(params_path or config.PARAMS_FILE)
    devices = device_model.DeviceModel(log=logs.append, adb=adb, params=params,
                                       threaded=threaded)
    capture = capture_module.CaptureController()
    # 先建浏览器：自动化的答案来源要拿它（S6b-2 起 browser 是默认来源）
    browser = browser_module.BrowserModel(
        params_path=params_path or config.PARAMS_FILE, log=LogRelay(logs))
    automation = automation_model.AutomationModel(
        params=params, devices=devices, capture=capture, log=logs.append,
        browser=browser)
    context = engine.rootContext()
    context.setContextProperty("Params", params)
    context.setContextProperty("Logs", logs)
    context.setContextProperty("Devices", devices)
    context.setContextProperty("Capture", capture)
    context.setContextProperty("Automation", automation)
    context.setContextProperty("Browser", browser)
    # 登录态与缓存：%LOCALAPPDATA%\CleanHelper\webprofile（见 ui/browser.py）。
    # QML 直接当字符串用，统一换成正斜杠免得反斜杠被当成转义。
    profile_dir, cache_dir = browser_module.profile_paths()
    context.setContextProperty("browserProfilePath",
                               profile_dir.replace("\\", "/"))
    context.setContextProperty("browserCachePath",
                               cache_dir.replace("\\", "/"))
    return ShellModels(params, logs, devices, capture, automation, browser)


def _qml_dir():
    """QML 目录：源码运行取本文件旁边；PyInstaller 打包后取解包/安装目录。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "ui", "qml")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "qml")


def _screen_area(window):
    """窗口所在屏幕的可用区域 (x, y, w, h)，已扣掉任务栏。"""
    screen = window.screen() if window is not None else None
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    geo = screen.availableGeometry()
    return geo.x(), geo.y(), geo.width(), geo.height()


# QML `ApplicationWindow` 的 `flags()` 里**不含**标题栏与三个系统按钮的 hint，
# 而 `setFlags()` 是照传入的 flags 重建原生窗口的：原样回灌得到一个没有
# 标题栏的窗口——真机实测 `WS_CAPTION` / `WS_SYSMENU` / `WS_MINIMIZEBOX` /
# `WS_MAXIMIZEBOX` 四个位全为 0，右上角最小化 / 最大化 / 关闭一起消失。
# 所以每次重建都得把这四个 hint 补回去。
_WINDOW_CHROME = (Qt.WindowTitleHint | Qt.WindowSystemMenuHint
                  | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)


def _flags_for_topmost(window, on):
    """算重建用的 flags：只改「置顶」这一位，标题栏那四个 hint 一律补齐。"""
    flags = window.flags() | _WINDOW_CHROME
    if on:
        return flags | Qt.WindowStaysOnTopHint
    return flags & ~Qt.WindowStaysOnTopHint


def _rebuild_native(window, on):
    """改置顶只能重建原生窗口，而重建会顺带丢掉几何与最大化状态，补回。"""
    state = window.windowState()
    geo = window.geometry()
    window.setFlags(_flags_for_topmost(window, on))
    window.resize(geo.width(), geo.height())
    window.setPosition(geo.x(), geo.y())
    window.show()
    if state != Qt.WindowNoState:
        window.setWindowState(state)


def _apply_state(window, params_path):
    """把记下来的几何与置顶套到窗口上；记的位置已离屏就交给系统居中。"""
    w, h, x, y = settings.load_window_state(params_path, _screen_area(window))
    topmost = bool(settings.read_params(params_path).get("window_topmost", False))
    # 顺序要紧：setFlags 会重建原生窗口，重建会把刚设的尺寸位置抹掉，
    # 所以先改标志、后套几何，最后再显示一次
    if topmost:
        window.setFlags(_flags_for_topmost(window, True))
    window.resize(w, h)
    if x is not None:
        window.setPosition(x, y)
    if topmost:
        window.show()
    print(f"[qt] 窗口 {w}x{h} 位置 {'居中' if x is None else f'({x}, {y})'} "
          f"置顶 {'开' if topmost else '关'}")


def _remember_state(window, params_path):
    """退出时记住几何。最大化时不存铺满屏的尺寸，存还原后的大小。"""
    if window.visibility() == QWindow.Maximized:
        geo = window.normalGeometry()
    else:
        geo = window.geometry()
    error = settings.save_window_state(
        params_path, settings.store(geo.x(), geo.y(), geo.width(), geo.height()))
    if error:
        print(f"[qt] 窗口位置保存失败：{error}")


def _load_theme(params_path):
    """params.json 的 ui_theme → 合法键；缺失或坏值回落默认（light，开箱浅色）。"""
    return theme.from_params(settings.read_params(params_path))


def _preview_item(window):
    """QML 里 objectName 为 previewCanvas 的画布；没找到返回 None。"""
    return window.findChild(QObject, "previewCanvas")


def _start_preview(window, app):
    """把真机画面接到预览画布上。

    没有画布（QML 改了结构）或没有设备都只是少一块画面，不能影响外壳启动：
    预览线程自己会在状态回调里说一句为什么没起来。
    """
    item = _preview_item(window)
    if item is None:
        return None
    source = preview_source.PreviewSource(
        on_frame=lambda frame: item.setFrame(frame, {}, "other"),
        on_status=lambda message: print("[qt] " + message))
    app.aboutToQuit.connect(source.stop)
    source.start()
    return source


def _follow_device(models, source):
    """设备页连上哪台，预览就切到哪台。

    必须走 `switch()`：它会改目标并叫醒预览线程，由线程自己重挑设备。
    以前的 `stop() + set_serial() + start()` 要在 GUI 线程 join 预览线程
    （它可能正卡在一次 adb screencap 里），点“连接”后窗口要僵最多 1 秒。
    """
    if source is None:
        return
    models.devices.serialSelected.connect(source.switch)


def _apply_topmost(window, on):
    """切置顶。`setFlag` 会重建原生窗口，标志与几何都得按 `_rebuild_native` 补。"""
    flag = Qt.WindowStaysOnTopHint
    if bool(window.flags() & flag) == bool(on):
        return
    _rebuild_native(window, bool(on))


class LogRelay(QObject):
    """工作线程 → 日志页的一条消息。

    `LogModel` 只在 GUI 线程改；预热线程与全局 Esc 钩子都活在别处，
    统一走信号排队（AutoConnection 跨线程自动转队列）。
    """

    message = Signal(str)

    def __init__(self, logs, parent=None):
        super().__init__(parent)
        self.message.connect(logs.append)

    def __call__(self, text):
        self.message.emit(text)


def _start_ocr_warmup(note):
    """后台预热 OCR 模型（与 Tk 版同节奏）。

    懒加载后模型不再拖住启动，但不预热的话那 20~30 秒会挤到第一题里，
    用户看到的是“点了启动没反应”。预热失败只记日志，不拦住程序。
    """
    def worker():
        note("OCR 引擎预热开始（首次加载模型，可能需要数十秒，"
             "期间窗口可正常操作）…")
        from core import ocr
        ok, seconds, error = ocr.warm_up()
        if ok:
            note("OCR 引擎预热完成，耗时 %.1fs。" % seconds)
        else:
            note("OCR 引擎预热失败（%.1fs）：%s" % (seconds, error))

    thread = threading.Thread(target=worker, name="qt-ocr-warmup", daemon=True)
    thread.start()
    return thread


def _setup_global_esc(models):
    """把全局 Esc 接到 `Automation.stop()`；keyboard 库缺了就只留窗口内。

    与 Tk 版一致：不拦截按键（`suppress=False`），没装 keyboard 也能用
    按钮与窗口内的 Esc 停止。
    """
    try:
        import keyboard
    except ImportError:
        models.logs.append("未安装 keyboard 库，Esc 仅在本窗口聚焦时生效。")
        return None
    try:
        hotkey = keyboard.add_hotkey(
            "esc", lambda: models.automation.stop(), suppress=False)
    except Exception as e:                      # noqa: BLE001 —— 钩子装不上不致命
        models.logs.append("全局 Esc 监听启用失败：%s" % e)
        return None
    models.logs.append("已启用全局 Esc 监听（不拦截按键）。")
    return hotkey


def _release_hotkey(hotkey):
    """退出前摘掉全局热键（不摘会让钩子线程拖住解释器退出）。"""
    if hotkey is None:
        return
    try:
        import keyboard
        keyboard.remove_hotkey(hotkey)
    except Exception:                           # noqa: BLE001 —— 退出了就算了
        pass


def _init_webengine():
    """初始化 WebEngine（S6b 探针结论：必须在 `QGuiApplication` 之前）。

    初始化失败不算致命：外壳照常起来，AI 页显示“未接入”，其余四页不受影响。
    没有 QtWebEngine 的机器多半是精简发行版，不能因为一个页就把整个程序挡掉。
    """
    try:
        from PySide6.QtWebEngineQuick import QtWebEngineQuick
    except ImportError as e:
        print(f"[qt] 未安装 QtWebEngine，AI 网页不可用：{e}")
        return False
    try:
        QtWebEngineQuick.initialize()
    except Exception as e:                      # noqa: BLE001 —— 不拦启动
        print(f"[qt] QtWebEngine 初始化失败：{e}")
        return False
    return True


def run(argv=None):
    """进程入口（`main.py` 调这里）。返回进程退出码。"""
    argv = list(sys.argv if argv is None else argv)
    QCoreApplication.setApplicationName(APP_TITLE)
    QCoreApplication.setApplicationVersion(config.APP_VERSION)
    # WebEngine（S6）要求先设组织名，否则会往默认目录写配置
    QCoreApplication.setOrganizationName("CleanHelper")

    started = time.perf_counter()
    webengine_ok = _init_webengine()
    app = QGuiApplication(argv)
    engine = QQmlApplicationEngine()
    models = bind_models(engine)
    # 日志页与终端同口径（S6b-6）：`js:` 这类 Chromium 噪音在两边都滤掉，
    # 其余的 print / 告警全进日志页。必须赶在 QML 载入前装——页面里的告警
    # 正是用户嫌“日志过于精简”时看不到的那部分。
    console.install(models.logs)
    models.params.saveFailed.connect(
        lambda message: models.logs.append("参数保存失败：%s" % message))
    current_theme = _load_theme(config.PARAMS_FILE)
    engine.rootContext().setContextProperty("initialThemeKey", current_theme)
    engine.load(QUrl.fromLocalFile(os.path.join(_qml_dir(), QML_MAIN)))
    if not engine.rootObjects():
        print("[qt] QML 载入失败，请检查 ui/qml/Main.qml")
        return 1
    elapsed = time.perf_counter() - started
    # flush：冷启验收要在进程外部读到这一行（管道默认全缓冲）
    print(f"[qt] QML 载入 {elapsed:.2f}s 主题 {current_theme}", flush=True)

    window = engine.rootObjects()[0]
    _apply_state(window, config.PARAMS_FILE)
    # 框选器：Main.qml 里那个全屏覆盖层窗口，载入后才能交出去
    models.capture.attach(window.findChild(QObject, "captureOverlay"))
    source = _start_preview(window, app)
    _follow_device(models, source)
    models.params.topmostChanged.connect(
        lambda: _apply_topmost(window, models.params.topmost))
    app.aboutToQuit.connect(lambda: _remember_state(window, config.PARAMS_FILE))
    # 挂起的参数改动（800ms 还没到）与 scrcpy 子进程都在退出前收尾
    app.aboutToQuit.connect(models.params.flush)
    app.aboutToQuit.connect(models.devices.stop)
    app.aboutToQuit.connect(models.automation.stop)

    relay = LogRelay(models.logs)
    hotkey = _setup_global_esc(models)
    app.aboutToQuit.connect(lambda: _release_hotkey(hotkey))

    models.logs.append("[qt] 外壳已就绪：设备 / AI 网页 / 答题 / 日志 / 设置五页（S6b）")
    if not webengine_ok:
        models.logs.append("内置浏览器不可用：AI 网页页会显示“未接入”，其余功能不受影响。")
    # 启动即刷新一次设备列表：Tk 时代也是这个节奏，用户不用先点刷新
    models.devices.refresh()
    # 预热放在首帧之后：先让窗口出来，再谈模型加载
    _start_ocr_warmup(relay)
    return app.exec()
