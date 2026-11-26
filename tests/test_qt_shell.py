# -*- coding: utf-8 -*-
"""Qt 外壳冒烟（V4 S5.1/S5.2）：QML 能载入、几何能套上去、主题与组件可用。

一律跑 `offscreen` 平台插件：不开真窗口、不需要桌面，CI 里也能过。
没装 PySide6 的环境整类跳过——S5.1 之前的老环境不该因为这条红。
"""

import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication, QWindow
    from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent

    import ui.app as qt_app
    from ui import settings, theme

    HAVE_QT = True
except ImportError:          # pragma: no cover - 只在没装 PySide6 时走
    HAVE_QT = False


def cleanup_dir(path):
    """临时目录删除（addCleanup 用，不在 lambda 里塞循环）。"""
    for name in os.listdir(path):
        os.remove(os.path.join(path, name))
    os.rmdir(path)


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class MainQmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # QGuiApplication 全局只能有一个；多次 discover 时复用已有的
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.engine = QQmlApplicationEngine()
        mc = os.path.join(qt_app._qml_dir(), qt_app.QML_MAIN)
        assert os.path.isfile(mc), mc
        cls.engine.load(QUrl.fromLocalFile(mc))

    @classmethod
    def tearDownClass(cls):
        for win in cls.engine.rootObjects():
            win.setVisible(False)
        cls.engine.deleteLater()

    def setUp(self):
        roots = self.engine.rootObjects()
        self.assertEqual(len(roots), 1, "Main.qml 应当只有窗口这一个根对象")
        self.win = roots[0]
        # 同一窗口在各条测试间复用：先回到 QML 里写的默认尺寸，
        # 否则改了尺寸的用例会让后面的断言按执行顺序红绿
        self.win.resize(1180, 800)

    def test_window_loaded(self):
        """窗口起来了：标题、默认尺寸与 QML 里写的一致。"""
        self.assertEqual(self.win.title(), "大扫除小助手")
        self.assertEqual((self.win.width(), self.win.height()), (1180, 800))
        self.assertIsInstance(self.win, QWindow)

    def test_qml_dir_resolves(self):
        self.assertTrue(os.path.isfile(
            os.path.join(qt_app._qml_dir(), qt_app.QML_MAIN)))

    def test_default_theme_is_light(self):
        """没注入 initialThemeKey 时走 QML 初值：必须与 theme.DEFAULT_THEME 一致（开箱浅色）。

        这条盯的是"两个默认值不能各说各话"——改一个忘一个就会在真机上退回深色。
        """
        self.assertEqual(theme.DEFAULT_THEME, "light")
        self.assertEqual(self.win.property("themeName"), "MAA 浅色")
        self.assertEqual(self.win.property("color").name(), "#f4f4f6")

    def test_apply_state_matches_restore(self):
        """套上去的尺寸与 restore 的结论一致（屏幕比默认窗口小时会被夹住）。"""
        tmp = tempfile.mkdtemp()
        self.addCleanup(cleanup_dir, tmp)
        path = os.path.join(tmp, "params.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"ui_window": {"x": 50, "y": 60, "w": 1000, "h": 700}},
                      f, ensure_ascii=False)
        qt_app._apply_state(self.win, path)
        area = qt_app._screen_area(self.win)
        w, h, x, y = settings.restore({"x": 50, "y": 60, "w": 1000, "h": 700},
                                      area)
        self.assertEqual((self.win.width(), self.win.height()), (w, h))
        if x is not None:           # offscreen 屏下 setPosition 不一定生效
            self.assertEqual((self.win.x(), self.win.y()), (x, y))

    def test_remember_state_writes_ui_window(self):
        """关窗时把几何写回 params，别的键不丢。"""
        tmp = tempfile.mkdtemp()
        self.addCleanup(cleanup_dir, tmp)
        path = os.path.join(tmp, "params.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"prompt": "只回字母"}, f, ensure_ascii=False)
        qt_app._remember_state(self.win, path)
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn(settings.PARAM_KEY, data)
        self.assertEqual(data["prompt"], "只回字母")
        self.assertEqual(set(data[settings.PARAM_KEY]),
                         set(settings.FIELDS))


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class ThemeAndComponentsTest(unittest.TestCase):
    """S5.2：Theme 单例随 params 注入、可切、非法键回落；7 个组件都能实例化。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.engine = QQmlApplicationEngine()
        # 每个 engine 的 QML 单例是各自一份，所以这里注入的主题不会污染 MainQmlTest
        cls.engine.rootContext().setContextProperty("initialThemeKey", "green")
        cls.engine.load(QUrl.fromLocalFile(
            os.path.join(qt_app._qml_dir(), qt_app.QML_MAIN)))
        roots = cls.engine.rootObjects()
        cls.win = roots[0] if roots else None

    @classmethod
    def tearDownClass(cls):
        for win in cls.engine.rootObjects():
            win.setVisible(False)
        cls.engine.deleteLater()

    def setUp(self):
        if self.win is None:
            self.fail("Main.qml 未载入")

    def test_initial_theme_from_context(self):
        self.assertEqual(self.win.property("themeKey"), "green")
        self.assertEqual(self.win.property("themeName"), "深墨绿")

    def test_theme_switch_and_fallback(self):
        self.win.setProperty("themeKey", "taupe")
        self.assertEqual(self.win.property("themeName"), "暖驼棕")
        # 非法键不能让颜色变 undefined：与 theme.normalize 同口径回落默认（light）
        self.win.setProperty("themeKey", "bogus")
        self.assertEqual(self.win.property("themeName"), "MAA 浅色")
        self.win.setProperty("themeKey", "green")

    def test_theme_keys_match_python(self):
        keys = self.win.property("themeKeys").toVariant()
        self.assertEqual(list(keys), list(theme.THEME_ORDER))

    def _theme_probe(self):
        """用内联组件读 Theme 单例（QQmlEngine.singletonInstance 要 uri，目录 import 没有）。

        关键两点：baseUrl 要落在 qml 目录里、import 写成 `"."`；写成绝对 URL
        时 isReady() 会是 False 且 errors() 为空，很难查。同一个 engine 共享
        同一个单例，所以这里的取值能反映 win 当前的主题。
        """
        src = ("import QtQuick\n"
               "import \".\"\n"
               "QtObject {\n"
               "    property color bg: Theme.bg\n"
               "    property color text: Theme.text\n"
               "    property color ok: Theme.ok\n"
               "    property color warn: Theme.warn\n"
               "    property color error: Theme.error\n"
               "}")
        comp = QQmlComponent(self.engine)
        comp.setData(src.encode("utf-8"),
                     QUrl.fromLocalFile(os.path.join(qt_app._qml_dir(), "Probe.qml")))
        self.assertTrue(comp.isReady(),
                        "; ".join(e.toString() for e in comp.errors()))
        self._keep = comp                              # 防 comp 被 GC 连带删对象
        return comp.create()

    def test_light_theme_palette(self):
        """第 5 套 light：白卡 + 浅灰底，与深色四套互斥地切换。"""
        self.win.setProperty("themeKey", "light")
        self.assertEqual(self.win.property("themeName"), "MAA 浅色")
        self.assertEqual(self.win.property("color").name(), "#f4f4f6")

        probe = self._theme_probe()
        self.assertEqual(probe.property("bg").name(), "#f4f4f6")
        self.assertEqual(probe.property("text").name(), "#1a1a1c")
        # 浅底上亮绿/亮红对比不足，必须换成加深版
        self.assertEqual(probe.property("ok").name(), "#1b7f4b")
        self.assertEqual(probe.property("warn").name(), "#a9640f")
        self.assertEqual(probe.property("error").name(), "#c22f27")

        # 切回深色：底变深、语义色回到共用常量
        self.win.setProperty("themeKey", "ink")
        self.assertEqual(probe.property("bg").name(), "#1a1a1c")
        self.assertEqual(probe.property("ok").name(), "#4caf7d")
        self.assertEqual(probe.property("error").name(), "#e5534b")

    def test_components_instantiate(self):
        """7 个组件逐个编译并创建，一个不能少。

        comps / objs 必须留着引用：QQmlComponent 一旦被 GC，它创建出来的
        对象也会跟着没，后面的断言就会撞“C++ object already deleted”。
        """
        names = sorted(n for n in os.listdir(os.path.join(qt_app._qml_dir(), "components"))
                       if n.endswith(".qml"))
        self.assertEqual(len(names), 7, names)
        comps, made = [], []
        for name in names:
            comp = QQmlComponent(self.engine, QUrl.fromLocalFile(
                os.path.join(qt_app._qml_dir(), "components", name)))
            self.assertTrue(comp.isReady(),
                            "%s: %s" % (name, "; ".join(e.toString() for e in comp.errors())))
            obj = comp.create()
            self.assertIsNotNone(obj, name)
            comps.append(comp)
            made.append(obj)
        self.assertEqual(len(made), 7)

    def test_log_panel_append_and_trim(self):
        comp = QQmlComponent(self.engine, QUrl.fromLocalFile(
            os.path.join(qt_app._qml_dir(), "components", "LogPanel.qml")))
        self._keep = comp                                  # 防 comp 被 GC 连带删对象
        panel = comp.create()
        panel.setProperty("maxLines", 3)
        for i in range(5):
            panel.append("行%d" % i)
        self.assertEqual(panel.property("count"), 3)
        self.assertEqual(panel.lineAt(0), "行2")
        self.assertEqual(panel.dump(), "行2\n行3\n行4")
        panel.clear()
        self.assertEqual(panel.property("count"), 0)

    def test_toggle_row_properties(self):
        comp = QQmlComponent(self.engine, QUrl.fromLocalFile(
            os.path.join(qt_app._qml_dir(), "components", "ToggleRow.qml")))
        self._keep = comp
        row = comp.create()
        row.setProperty("text", "窗口置顶")
        row.setProperty("checked", True)
        self.assertEqual(row.property("text"), "窗口置顶")
        self.assertTrue(row.property("checked"))


if __name__ == "__main__":
    unittest.main()