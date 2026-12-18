# -*- coding: utf-8 -*-
"""设备侧读 App 的显示名（S14）：日志里念「数智江南」（com.jnbank.jnsg）。

名字不能写死——换个单位装的就是别的 App（甚至同一家换套皮肤也要换名）。设备
又不直接给：`dumpsys package` / `pm dump` 只吐 `labelRes=0x7f120086`，没有字符串。

真机取证（46HDU19821003257 / Android 10，`_build/s13_live/_probe_arsc*.py`）：

    pm dump com.jnbank.jnsg            → 记录里 dataDir=/data/user/0/com.jnbank.jnsg
                                          紧跟一行 compat={480dpi} labelRes=0x7f120086
    pm path com.jnbank.jnsg            → /data/app/…/base.apk
    exec-out unzip -p <apk> resources.arsc → 2563964 字节（设备自带 unzip）
    按资源 id 查全局字符串表              → 「数智江南」

整条链路只读、超时短；**任何一步失败都回空串**，日志退回只念包名，绝不挡住起跑。
"""

import re
import struct

# `dataDir=/data/user/0/<包名>` 或 `/data/user_de/0/<包名>`：用来判断 labelRes 属于谁，
# `pm dump` 里也夹着别的包（launcher、输入法…）的记录。
_DATA_DIR_RE = re.compile(r"dataDir=/data/user(?:_de)?/\d+/([A-Za-z0-9_.]+)")
_PKG_LINE_RE = re.compile(r"packageName=([A-Za-z0-9_.]+)")
_LABEL_RES_RE = re.compile(r"labelRes=0x([0-9a-fA-F]+)")

# 资源表里的块类型
_STRING_POOL = 0x0001
_PACKAGE = 0x0200
_TYPE = 0x0201
_TYPE_FLAG_COMPLEX = 0x0001
_VALUE_STRING = 0x03

DEFAULT_TIMEOUT = 8.0          # 起跑日志不该等太久：读不到就不念名字


def label_of(adb, package, timeout=DEFAULT_TIMEOUT):
    """返回 App 的显示名；拿不到就回空串（调用方只念包名）。"""
    if adb is None or not package:
        return ""
    try:
        res_id = _label_res(adb, package, timeout)
        if not res_id:
            return ""
        apk = _apk_path(adb, package, timeout)
        if not apk:
            return ""
        blob = _entry(adb, apk, "resources.arsc", timeout)
        return _tidy(_resolve(blob, res_id)) if blob else ""
    except Exception:                                   # noqa: BLE001
        # 名字只是锦上添花：设备没 unzip、包被拆成 split apk、表结构变了……都算了
        return ""


def _tidy(text):
    """名字容错：去空白、太长的不像应用名。"""
    text = (text or "").strip()
    if not text or len(text) > 30 or "\n" in text:
        return ""
    return text


def _label_res(adb, package, timeout):
    """从 `pm dump` 里找属于这个包的 `labelRes`；多条记录按出现次数投票。"""
    text = adb._run(adb._device_args() + ["shell", "pm", "dump", package],
                    timeout=timeout)
    votes = {}
    current = ""
    for line in text.splitlines():
        found = _DATA_DIR_RE.search(line)
        if found:
            current = found.group(1)
        else:
            found = _PKG_LINE_RE.search(line)
            if found:
                current = found.group(1)
        found = _LABEL_RES_RE.search(line)
        if found and current == package:
            res_id = int(found.group(1), 16)
            votes[res_id] = votes.get(res_id, 0) + 1
    if not votes:
        return 0
    return max(votes.items(), key=lambda item: item[1])[0]


def _apk_path(adb, package, timeout):
    """`package:/data/app/…/base.apk` → 路径；取不到回空串。"""
    text = adb._run(adb._device_args() + ["shell", "pm", "path", package],
                    timeout=timeout)
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("package:") and line.endswith(".apk"):
            return line[len("package:"):]
    return ""


def _entry(adb, apk, name, timeout):
    """用设备自带的 unzip 只抠出 APK 里的一个文件（整包动辄上百 MB，不拉）。"""
    return adb._run(adb._device_args() + ["exec-out", "unzip -p %s %s" % (apk, name)],
                    binary=True, timeout=timeout)


# ----------------------------------------------------------------------
# resources.arsc：够用就好的解析器（只查一个字符串资源）
# ----------------------------------------------------------------------
def _u16(blob, at):
    return struct.unpack_from("<H", blob, at)[0]


def _u32(blob, at):
    return struct.unpack_from("<I", blob, at)[0]


def _chunks(blob, start, end):
    """按块长往下走：每块开头是 (type, headerSize, size)。"""
    pos = start
    while pos + 8 <= end:
        ctype, header, size = struct.unpack_from("<HHI", blob, pos)
        if size < 8 or pos + size > end:
            return
        yield ctype, header, pos, size
        pos += size


def _string_pool(blob, at):
    """全局字符串表；UTF-8 池与 UTF-16 池两种编码都认。"""
    count = _u32(blob, at + 8)
    flags = _u32(blob, at + 16)
    strings_at = at + _u32(blob, at + 20)
    head = _u16(blob, at + 2)
    utf8 = bool(flags & 0x100)
    out = []
    for index in range(count):
        pos = strings_at + _u32(blob, at + head + 4 * index)
        if utf8:
            # 先是 1~2 字节的“字符数”，再是 1~2 字节的“字节数”，然后是内容
            size = blob[pos]
            pos += 1
            if size & 0x80:
                size = ((size & 0x7f) << 8) | blob[pos]
                pos += 1
            size = blob[pos]
            pos += 1
            if size & 0x80:
                size = ((size & 0x7f) << 8) | blob[pos]
                pos += 1
            out.append(blob[pos:pos + size].decode("utf-8", "replace"))
        else:
            size = _u16(blob, pos)
            pos += 2
            if size & 0x8000:
                size = ((size & 0x7fff) << 16) | _u16(blob, pos)
                pos += 2
            out.append(blob[pos:pos + 2 * size].decode("utf-16-le", "replace"))
    return out


def _locale(blob, type_pos):
    """type 块自带的限定符（`zh-CN` / `default`），用于挑最合适的那份。"""
    config_at = type_pos + 20
    if _u32(blob, config_at) < 12:
        return "default"
    lang = blob[config_at + 8:config_at + 10].decode("ascii", "replace").strip("\x00")
    country = blob[config_at + 10:config_at + 12].decode("ascii", "replace").strip("\x00")
    if not lang:
        return "default"
    return "%s-%s" % (lang, country) if country else lang


def _resolve(blob, res_id):
    """按资源 id（0xPPTTEEEE）查字符串：先 zh-CN，再 default，最后随便一份。

    表结构对不上（老版本资源表、截断、split apk 缺资源）时一律回空串。
    """
    try:
        return _lookup(blob, res_id)
    except (struct.error, IndexError, ValueError, TypeError):
        return ""


def _lookup(blob, res_id):
    pool = _string_pool(blob, _u16(blob, 2))
    want_pkg = (res_id >> 24) & 0xff
    want_type = (res_id >> 16) & 0xff
    want_entry = res_id & 0xffff
    hits = []
    for ctype, header, pos, size in _chunks(blob, _u16(blob, 2), _u32(blob, 4)):
        if ctype != _PACKAGE or _u32(blob, pos + 8) != want_pkg:
            continue
        for sub, _sub_head, sub_pos, _sub_size in _chunks(blob, pos + header,
                                                          pos + size):
            if sub != _TYPE or blob[sub_pos + 8] != want_type:
                continue
            if want_entry >= _u32(blob, sub_pos + 12):
                continue
            offsets_at = sub_pos + _u16(blob, sub_pos + 2)
            offset = _u32(blob, offsets_at + 4 * want_entry)
            if offset == 0xffffffff:
                continue
            entry_at = sub_pos + _u32(blob, sub_pos + 16) + offset
            entry_size = _u16(blob, entry_at)
            if _u16(blob, entry_at + 2) & _TYPE_FLAG_COMPLEX:
                continue                                # bag 型条目没有值
            value_at = entry_at + entry_size
            if blob[value_at + 3] != _VALUE_STRING:
                continue
            index = _u32(blob, value_at + 4)
            if index < len(pool):
                hits.append((pool[index], _locale(blob, sub_pos)))
    if not hits:
        return ""
    for text, tag in hits:
        if tag.startswith("zh"):
            return text
    for text, tag in hits:
        if tag == "default":
            return text
    return hits[0][0]
