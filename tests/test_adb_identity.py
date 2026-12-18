# -*- coding: utf-8 -*-
"""S10：机型与前台包名（`adb shell getprop` / `dumpsys window`）。

两个能力都只做“读文本 + 认字段”，用假 `_run` 喂真机原样的输出即可，
不碰 adb（与 `tests/test_scrcpy_dedupe.py` 同一手法）。
"""

import unittest

from adb_service import AdbError, AdbService

GETPROP = "\n".join([
    "[ro.build.version.release]: [12]",
    "[ro.product.model]: [PCT-AL10]",
    "[ro.product.marketname]: [HONOR V20]",
    "[ro.config.marketing_name]: [HONOR V20]",
    "",
])

WINDOW = "\n".join([
    "  mCurrentFocus=Window{2a3f1c u0 com.jnbank.jnsg/com.jnbank.jnsg.ui.Main}",
    "  mFocusedApp=ActivityRecord{1b2c3d u0 com.jnbank.jnsg/.Main t42}",
    "",
])


def make_adb(text="", error=None):
    adb = AdbService()
    adb.serial = "SERIAL"
    calls = []

    def fake_run(args, binary=False):
        calls.append(list(args))
        if error:
            raise AdbError(error)
        return text

    adb._run = fake_run                 # 实例属性遮住方法，不碰真 adb
    return adb, calls


class ModelNameTest(unittest.TestCase):
    """`get_model()`：优先对外机型名，读不到才退内部型号。"""

    def test_marketing_name_wins(self):
        adb, calls = make_adb(GETPROP)
        self.assertEqual(adb.get_model(), "HONOR V20")
        self.assertEqual(calls[0][-2:], ["shell", "getprop"])

    def test_falls_back_to_marketname(self):
        adb, _calls = make_adb("[ro.product.marketname]: [ 荣耀 V20 ]\n"
                               "[ro.product.model]: [PCT-AL10]\n")
        self.assertEqual(adb.get_model(), "荣耀 V20")

    def test_falls_back_to_model(self):
        adb, _calls = make_adb("[ro.product.model]: [PCT-AL10]\n")
        self.assertEqual(adb.get_model(), "PCT-AL10")

    def test_nothing_readable_returns_empty(self):
        """一个键都没有就给空串：调用方退回 `adb devices -l` 的型号。"""
        adb, _calls = make_adb("随便几行\n没有方括号的键值\n")
        self.assertEqual(adb.get_model(), "")

    def test_explicit_serial_is_used(self):
        """刷新列表时还没选定设备：给序列号就查那一台，不动 `self.serial`。"""
        adb, calls = make_adb(GETPROP)
        self.assertEqual(adb.get_model("46HDU19821003257"), "HONOR V20")
        self.assertEqual(calls[0][:3], ["-s", "46HDU19821003257", "shell"])
        self.assertEqual(adb.serial, "SERIAL", "共享序列号不能被改")


class ForegroundPackageTest(unittest.TestCase):
    """`foreground_package()`：从焦点行里挑出 `包名/Activity` 的包名。"""

    def test_reads_current_focus(self):
        adb, calls = make_adb(WINDOW)
        self.assertEqual(adb.foreground_package(), "com.jnbank.jnsg")
        self.assertEqual(calls[0][-3:], ["shell", "dumpsys", "window"])

    def test_launcher_is_still_a_package(self):
        """停在桌面时读到的是 launcher：这是有效信息，不在这里替人挑掉。"""
        adb, _calls = make_adb(
            "  mCurrentFocus=Window{a u0 com.huawei.android.launcher/"
            "com.huawei.android.launcher.unihome.UniHomeLauncher}\n")
        self.assertEqual(adb.foreground_package(), "com.huawei.android.launcher")

    def test_special_activity_is_recognized(self):
        """`com.x/.Main` 这种省略包名的写法也要认（真机常见）。"""
        adb, _calls = make_adb("  mFocusedApp=ActivityRecord{b u0 com.x/.Main}\n")
        self.assertEqual(adb.foreground_package(), "com.x")

    def test_no_focus_line_returns_empty(self):
        adb, _calls = make_adb("  mCurrentFocus=null\n  mFocusedApp=null\n")
        self.assertEqual(adb.foreground_package(), "")


if __name__ == "__main__":
    unittest.main()
