# -*- coding: utf-8 -*-
"""Qt 外壳冒烟（V4 S5.1）：QML 能载入、几何能套上去。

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
    from PySide6.QtQml import QQmlApplicationEngine

    import ui.app as qt_app
    from ui import settings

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


if __name__ == "__main__":
    unittest.main()
