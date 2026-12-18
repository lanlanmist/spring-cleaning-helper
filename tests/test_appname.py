# -*- coding: utf-8 -*-
"""设备侧读 App 显示名 `core/appname.py`（S14）。

这里没有真机，也没有真的 APK：`resources.arsc` 由本文件的 `table()` 按
Android 资源表的块结构**现场拼一份**（全局字符串表 + 包段 + 类型段 + 条目），
`pm dump` 的文本也照真机那几行的样子写。真机结论见
`_build/s13_live/_probe_arsc.py`：`pm dump` 的 `labelRes=0x7f120086` 在
`resources.arsc` 里解得「数智江南」。
"""

import struct
import unittest

from core import appname


def pool(strings):
    """RES_STRING_POOL（UTF-8 池）：头 + 偏移表 + 内容。"""
    offsets = []
    body = b""
    for text in strings:
        raw = text.encode("utf-8")
        offsets.append(len(body))
        # 字符数（这里只放短串，1 字节够）+ 字节数 + 内容 + 结尾 0
        body += bytes([len(text), len(raw)]) + raw + b"\x00"
    head = 28
    count = len(strings)
    chunk = struct.pack("<HHIIIIII", 0x0001, head, head + 4 * count + len(body),
                        count, 0, 0x100, head + 4 * count, 0)
    return chunk + b"".join(struct.pack("<I", off) for off in offsets) + body


def type_chunk(type_id, entries, language="", country=""):
    """RES_TABLE_TYPE：一个配置下的条目表。`entries` 是 {序号: 字符串下标}。"""
    count = max(entries) + 1
    config = struct.pack("<I", 64) + b"\x00" * 4
    config += language.encode("ascii").ljust(2, b"\x00")[:2]
    config += country.encode("ascii").ljust(2, b"\x00")[:2]
    config = config.ljust(64, b"\x00")
    head = 20 + len(config)
    offsets = b""
    body = b""
    for index in range(count):
        if index in entries:
            offsets += struct.pack("<I", len(body))
            body += struct.pack("<HHI", 8, 0, 0)          # entry：无 bag
            body += struct.pack("<HBBI", 8, 0, 0x03, entries[index])
        else:
            offsets += struct.pack("<I", 0xffffffff)
    entries_at = head + len(offsets)
    return (struct.pack("<HHIBBHII", 0x0201, head, entries_at + len(body),
                        type_id, 0, 0, count, entries_at) + config
            + offsets + body)


def package(children, pkg_id=0x7f, name="com.demo"):
    """RES_TABLE_PACKAGE：头 288 字节，后跟类型串池、键串池与类型段。"""
    empty = pool([])
    type_strings_at = 288
    key_strings_at = type_strings_at + len(empty)
    body = empty + empty + b"".join(children)
    head = struct.pack("<HHII", 0x0200, 288, 288 + len(body), pkg_id)
    head += name.encode("utf-16-le").ljust(256, b"\x00")[:256]
    head += struct.pack("<IIII", type_strings_at, 0, key_strings_at, 0)
    head += struct.pack("<I", 0)                          # typeIdOffset
    return head + body


def table(strings, children):
    """RES_TABLE：头 12 字节 + 全局字符串表 + 一个包。"""
    body = pool(strings) + b"".join(children)
    return struct.pack("<HHII", 0x0002, 12, 12 + len(body), 1) + body


DUMP = """\
  mLastHomeActivityStartRecord:
    packageName=com.huawei.android.launcher processName=com.huawei.android.launcher
    dataDir=/data/user_de/0/com.huawei.android.launcher
    compat={480dpi} labelRes=0x7f1000b8 icon=0x7f0802be theme=0x2060013
  mStartActivity:
    packageName=com.demo processName=com.demo
    dataDir=/data/user/0/com.demo
    mActivityComponent=com.demo/.MainActivity
    compat={480dpi} labelRes=0x7f120086 icon=0x7f080195 theme=0x7f130031
    taskDescription: label="null" icon=null
    mStartActivity:
    dataDir=/data/user/0/com.demo
    compat={480dpi} labelRes=0x7f120086 icon=0x7f080195 theme=0x7f130031
"""


class FakeAdb(object):
    """只认 `pm dump` / `pm path` / `exec-out unzip` 三句。"""

    def __init__(self, dump=DUMP, path="package:/data/app/x/base.apk", blob=b""):
        self.dump = dump
        self.path = path
        self.blob = blob
        self.calls = []

    def _device_args(self):
        return ["-s", "SERIAL"]

    def _run(self, args, binary=False, timeout=None):
        self.calls.append((tuple(args), binary))
        tail = list(args[2:])
        if tail[:3] == ["shell", "pm", "dump"]:
            return self.dump
        if tail[:3] == ["shell", "pm", "path"]:
            return self.path
        if tail[:1] == ["exec-out"]:
            return self.blob
        raise AssertionError("没料到这条 adb 命令：%r" % (args,))


class LabelResTest(unittest.TestCase):
    def test_picks_the_label_of_our_package_not_the_launcher(self):
        self.assertEqual(appname._label_res(FakeAdb(), "com.demo", 8), 0x7f120086)

    def test_no_record_for_this_package_returns_zero(self):
        self.assertEqual(appname._label_res(FakeAdb(), "com.other", 8), 0)

    def test_dump_without_label_res_returns_zero(self):
        self.assertEqual(appname._label_res(FakeAdb(dump="packageName=com.demo"),
                                            "com.demo", 8), 0)


class ResolveTest(unittest.TestCase):
    def blob(self):
        # 字符串表：0=占位 1=数智江南 2=设置
        strings = ["占位", "数智江南", "设置"]
        return table(strings, [package([
            type_chunk(0x12, {0x86: 1}),
            type_chunk(0x12, {0x86: 2}, language="en", country="US"),
        ])])

    def test_resolves_a_resource_id_to_its_string(self):
        self.assertEqual(appname._resolve(self.blob(), 0x7f120086), "数智江南")

    def test_prefers_the_chinese_configuration(self):
        strings = ["占位", "数智江南", "JN Bank"]
        blob = table(strings, [package([
            type_chunk(0x12, {0x86: 2}, language="en", country="US"),
            type_chunk(0x12, {0x86: 1}, language="zh", country="CN"),
        ])])
        self.assertEqual(appname._resolve(blob, 0x7f120086), "数智江南")

    def test_missing_entry_returns_empty(self):
        self.assertEqual(appname._resolve(self.blob(), 0x7f120099), "")

    def test_broken_blob_does_not_raise(self):
        self.assertEqual(appname._resolve(b"\x02\x00\x0c\x00", 0x7f120086), "")


class LabelOfTest(unittest.TestCase):
    def test_full_chain_returns_the_name(self):
        blob = ResolveTest().blob()
        self.assertEqual(appname.label_of(FakeAdb(blob=blob), "com.demo"),
                         "数智江南")

    def test_without_adb_returns_empty(self):
        self.assertEqual(appname.label_of(None, "com.demo"), "")

    def test_adb_errors_are_swallowed(self):
        class Broken(object):
            def _device_args(self):
                raise RuntimeError("没连设备")

        self.assertEqual(appname.label_of(Broken(), "com.demo"), "")

    def test_missing_unzip_output_returns_empty(self):
        self.assertEqual(appname.label_of(FakeAdb(blob=b""), "com.demo"), "")

    def test_absurdly_long_name_is_dropped(self):
        strings = ["占位", "长" * 40]
        blob = table(strings, [package([type_chunk(0x12, {0x86: 1})])])
        self.assertEqual(appname.label_of(FakeAdb(blob=blob), "com.demo"), "")
