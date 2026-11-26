# -*- coding: utf-8 -*-
"""Qt 外壳引导（V4 S5.1 起，S5.2 加主题）。

当前做五件事，页面内容留给 5.4：

1. 起 `QGuiApplication`（不是 QApplication：目前没有 QtWidgets 控件，
   QGuiApplication 更轻，冷启少一截）；
2. 从 `ui/qml/Main.qml` 载入窗口——路径按 `__file__` 定位，PyInstaller
   onedir 打包后 QML 跟着 `ui/qml` 一起进包，S9 不用再改；
3. 把 `params.json` 的 `ui_theme` 归一化后注入 QML（`initialThemeKey`），
   由 `Main.qml` 写进 `Theme.current`——颜色本体只存在于 Theme.qml，
   Python 侧不抄一份色值；
4. 套窗口状态：`params.json` 的 `ui_window`（上次关在哪、多大）与
   `window_topmost`（Tk 时代就有的置顶键，两个外壳共用）；
5. 退出时把几何写回 `params.json`，与 Tk 的原子写同口径。

打印的 `[qt] QML 载入 …s` 是给 S5 的「冷启首帧 < 1.5s」验收留的数。
"""

import os
import sys
import time

# 直接 import 本模块（不经过 main.py --qt）时也跳过 Tk 专用的 DPI 设置；
# 必须在 import config 之前——config 在导入时就调 SetProcessDPIAware。
os.environ.setdefault("CLEANHELPER_QT_SHELL", "1")

from PySide6.QtCore import QCoreApplication, Qt, QUrl      # noqa: E402
from PySide6.QtGui import QGuiApplication, QWindow         # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine            # noqa: E402

import config                                              # noqa: E402
from ui import settings, theme                             # noqa: E402

APP_TITLE = "大扫除小助手"
# QML 入口文件名；窗口默认尺寸写在 QML 里，与 ui/settings.py 的 DEFAULT_W/H 对齐
QML_MAIN = "Main.qml"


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


def _apply_state(window, params_path):
    """把记下来的几何与置顶套到窗口上；记的位置已离屏就交给系统居中。"""
    w, h, x, y = settings.load_window_state(params_path, _screen_area(window))
    window.resize(w, h)
    if x is not None:
        window.setPosition(x, y)
    topmost = bool(settings.read_params(params_path).get("window_topmost", False))
    if topmost:
        window.setFlags(window.flags() | Qt.WindowStaysOnTopHint)
        window.show()          # setFlags 会重建原生窗口，重新显示一次才看得见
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


def run(argv=None):
    """进程入口（`main.py --qt` 调这里）。返回进程退出码。"""
    argv = list(sys.argv if argv is None else argv)
    QCoreApplication.setApplicationName(APP_TITLE)
    QCoreApplication.setApplicationVersion(config.APP_VERSION)
    # WebEngine（S6）要求先设组织名，否则会往默认目录写配置
    QCoreApplication.setOrganizationName("CleanHelper")

    started = time.perf_counter()
    app = QGuiApplication(argv)
    engine = QQmlApplicationEngine()
    current_theme = _load_theme(config.PARAMS_FILE)
    engine.rootContext().setContextProperty("initialThemeKey", current_theme)
    engine.load(QUrl.fromLocalFile(os.path.join(_qml_dir(), QML_MAIN)))
    if not engine.rootObjects():
        print("[qt] QML 载入失败，请检查 ui/qml/Main.qml")
        return 1
    elapsed = time.perf_counter() - started
    print(f"[qt] QML 载入 {elapsed:.2f}s 主题 {current_theme}")

    window = engine.rootObjects()[0]
    _apply_state(window, config.PARAMS_FILE)
    app.aboutToQuit.connect(lambda: _remember_state(window, config.PARAMS_FILE))
    return app.exec()
