# -*- coding: utf-8 -*-
"""跨进程 scrcpy 去重（S6b-6）：桌面上挂着上一次的镜像窗口时不再新开一个。

判据是设备端 `/proc/net/unix` 里的 `@scrcpy_<scid>`（真机实测：3 个窗口 =
3 个 scid，新起一个变 4、收掉回 3）。这里用假 `_run` 喂文本、用 mock 盯
Popen，不碰真机。
"""

import unittest
from unittest import mock

from adb_service import AdbError, AdbService

UNIX_HEADER = ("Num       RefCount Protocol Flags    Type St Inode Path")

UNIX_TEXT = "\n".join([
    UNIX_HEADER,
    "0000000000000000: 00000003 00000000 00000000 0001 03 19376778 @scrcpy_aaa",
    "0000000000000000: 00000003 00000000 00000000 0001 03 19376779 @scrcpy_aaa",
    "0000000000000000: 00000003 00000000 00000000 0001 03 19411010 @scrcpy_bbb",
    "0000000000000000: 00000002 00000000 00010000 0001 01 12345678 /dev/socket/adbd",
])


class FakeProc(object):
    """只提供 `poll()`：None=活着，数字=已退出。"""

    def __init__(self, code=None):
        self._code = code

    def poll(self):
        return self._code


def make_adb(text="", error=None):
    adb = AdbService()
    adb.scrcpy_path = "scrcpy.exe"
    adb.serial = "SERIAL"
    calls = []

    def fake_run(args, binary=False):
        calls.append(list(args))
        if error:
            raise AdbError(error)
        return text

    adb._run = fake_run                 # 实例属性遮住方法，测试不碰真 adb
    return adb, calls


class SessionsTest(unittest.TestCase):

    def test_scid_are_unique(self):
        adb, _calls = make_adb(UNIX_TEXT)
        self.assertEqual(adb.scrcpy_sessions(),
                         ["@scrcpy_aaa", "@scrcpy_bbb"])

    def test_header_and_other_sockets_are_ignored(self):
        adb, calls = make_adb(UNIX_HEADER)
        self.assertEqual(adb.scrcpy_sessions(), [])
        self.assertEqual(calls[0][-3:], ["shell", "cat", "/proc/net/unix"])

    def test_query_failure_is_not_fatal(self):
        """查不到就当没有：宁可多开一个窗口，也不要卡住连接。"""
        adb, _calls = make_adb(error="adb 返回错误：device offline")
        self.assertEqual(adb.scrcpy_sessions(), [])


class LaunchTest(unittest.TestCase):

    def test_skips_launch_when_a_session_already_exists(self):
        adb, _calls = make_adb(UNIX_TEXT)
        with mock.patch("adb_service.subprocess.Popen") as popen:
            used = adb.launch_scrcpy(("--stay-awake",))
        self.assertFalse(popen.called, "已有会话时不该再起一个 scrcpy")
        self.assertIn("跳过启动", used)
        self.assertIn("2 个", used)

    def test_launches_when_no_session_is_left(self):
        adb, _calls = make_adb(UNIX_HEADER)
        with mock.patch("adb_service.subprocess.Popen") as popen:
            used = adb.launch_scrcpy(("--stay-awake",))
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(popen.call_args[0][0],
                         ["scrcpy.exe", "-s", "SERIAL", "--stay-awake"])
        self.assertTrue(used.startswith("已启动"))

    def test_own_live_process_is_not_duplicated(self):
        adb, calls = make_adb(UNIX_TEXT)
        adb._scrcpy_proc = FakeProc(None)
        with mock.patch("adb_service.subprocess.Popen") as popen:
            used = adb.launch_scrcpy()
        self.assertFalse(popen.called)
        self.assertEqual(used, "已在运行，未重复启动")
        self.assertEqual(calls, [], "自己还活着时不必去查设备")

    def test_own_dead_process_does_not_block_a_new_window(self):
        """用户关掉窗口后 `poll()` 有值：这次要照常起新的。"""
        adb, _calls = make_adb(UNIX_HEADER)
        adb._scrcpy_proc = FakeProc(0)
        self.assertFalse(adb.scrcpy_running())
        with mock.patch("adb_service.subprocess.Popen") as popen:
            adb.launch_scrcpy()
        self.assertEqual(popen.call_count, 1)


if __name__ == "__main__":
    unittest.main()
