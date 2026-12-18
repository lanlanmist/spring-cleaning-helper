# -*- coding: utf-8 -*-
"""CDP 通道（V4 S7.4）：直接读 WebView 的 DOM，不走 OCR。

`tools/cdp_probe.py` 已经证明这条路能走通：单次读取 13~34ms，OCR 通道约
1.3s，而且 OCR 会把 `hwclock` 认成 `Jhwclock`。但它是诊断脚本——端口写死
9222、不留清理、出错直接 `SystemExit`。本模块把它做成能进生产流程的样子：

- **端口按 pid 动态取**：`adb forward tcp:<port>` 是宿主机上的**全局**端口，
  固定用一个值迟早会撞（Chrome 调试常用 9222），旧进程崩溃后还会留下一条
  指向死 socket 的映射。这里把 pid 折进端口号（`9300 + pid % 200`），
  每次连之前都重新读 `/proc/net/unix` 现发现，App 重启换了 pid 也能接上；
- **`close()` 收拾干净**：关 WebSocket，再 `adb forward --remove tcp:<port>`。
  `close()` 可重复调用，第二次是一条 adb 命令都不发；
- **出错只抛 `CdpError`**：不 `SystemExit`、不往 stdout 打印。调用方拿到异常
  就知道该走 `read_quiz()` 的 OCR 回退——CDP 只能更快，不能成为唯一通道；
- **失败自愈一次**：WebSocket 断掉多半是 App 重启（pid、socket 名都变了），
  所以读失败时先 `close()` 再重连重读一遍，两遍都失败才抛出去。
- **交出去之前先归整**：真机 DOM 里题干是 `[题目：]借款人…`、选项文字是
  `A.A:正确`（「A.」与「A:正确」两层 span 各带一次字母），原样丢给 Session
  会污染题干与选项。`normalize_quiz()` 负责擦掉这两处标记，`raw` 保留原文。

本模块不 import `core.spine` / `core.supermode`：`read_quiz()` 的两个入参都是
鸭子类型（有 `quiz()` 和 `wait_page()` 就够），测试可以塞桩，也不会有循环
import。JS 表达式原样搬自探针——页面结构是目标 App 的事实，别在搬家的路上
顺手改它。

**S17 修正（2026-12-03）**：`/proc/net/unix` 里可能同时挂着**别的 App** 的
`webview_devtools_remote_*`。真机上目标 App（pid 28982）与 NGA 客户端
（pid 19815）各有一个，NGA 那个排在后面——旧逻辑“取最后一个”于是把 CDP 连到
NGA 帖子页，`document.querySelector('.card')` 永远为 0，`read_quiz()` 每题都
回退 OCR（日志里只有「CDP 没读出答题页」，16ms 说明链路本身是通的）。现在按
`package` 认领 pid（`cat /proc/<pid>/cmdline` 拿进程名），认不出才退回旧行为。
"""

import base64
import json
import os
import re
import socket
import struct
import time
import urllib.request

from adb_service import AdbError
from core.hooks import NULL_HOOKS, emit

DEFAULT_PORT = 9300           # 端口基址（避开 9222：Chrome 调试常用）
PORT_SPAN = 200               # pid 折进 %200，实际落在 9300~9499
SOCKET_HINT = "webview_devtools_remote"
HTTP_TIMEOUT_S = 8.0          # 取 /json/list
WS_TIMEOUT_S = 10.0           # WebSocket 连上来的握手超时
READ_RETRIES = 2              # 读失败重连一次：多半是 App 重启换了 pid


class CdpError(Exception):
    """CDP 通道不可用：没开调试、端口打不通、JS 报错、对端关连接。"""


# ---------------------------------------------------------------------------
# 发现 socket 与端口
# ---------------------------------------------------------------------------


def port_for_pid(pid, base=DEFAULT_PORT, span=PORT_SPAN):
    """把 pid 折成本地转发端口；pid 不是数字时退回基址。"""
    try:
        value = int(pid)
    except (TypeError, ValueError):
        return base
    return base + abs(value) % span


def parse_sockets(text):
    """从 `/proc/net/unix` 输出里取 `[(socket 名, pid), ...]`（按出现顺序）。

    行形如 `... @webview_devtools_remote_31634`；同一台机器上可能有多个
    WebView 进程，取最后一个（最新的那个）与探针保持一致。

    名字**去掉前导 `@`**：`@` 是 /proc 里抽象 socket 的标记，而
    `adb forward localabstract:` 要的是裸名字，带上 `@` 会映射到
    `\\0@webview...` 这个不存在的地址。
    """
    found = []
    for line in (text or "").splitlines():
        index = line.find(SOCKET_HINT)
        if index < 0:
            continue
        name = line[index:].strip()
        if not name:
            continue
        found.append((name, name.rsplit("_", 1)[-1]))
    return found


def latest_socket(text):
    """取最新的 WebView 调试 socket；没有返回 None。"""
    found = parse_sockets(text)
    return found[-1] if found else None


def process_name(text):
    """`cat /proc/<pid>/cmdline` 的输出 → 进程名（argv[0]）。

    真机上是 `com.jnbank.jnsg` 后面跟一串 NUL 填充；带参数的进程是
    `argv0\\0argv1\\0…`。adb shell 一路转过来可能把 NUL 变成空格，两种都吃。
    """
    head = (text or "").replace("\x00", " ").replace("\r", " ")
    tokens = head.split()
    return tokens[0] if tokens else ""


def pick_page(pages, want=None):
    """从 `/json/list` 结果里挑一个 page 目标。

    `want` 为空时优先 `description` 里标了 `"visible":true` 的那个；给了
    `want` 就按 url/hash 子串匹配（例如 `szjnXxqh`）。
    """
    pages = [p for p in (pages or []) if p.get("type") == "page"]
    if not pages:
        raise CdpError("没有可用的 CDP page 目标。")
    if want:
        hit = [p for p in pages if want in p.get("url", "")]
        if not hit:
            raise CdpError("没有匹配 %r 的页面，现有：%s"
                           % (want, [p.get("url") for p in pages]))
        return hit[0]
    pages = sorted(pages,
                   key=lambda p: '"visible":true' not in p.get("description", ""))
    return pages[0]


# ---------------------------------------------------------------------------
# 取值表达式（搬自 tools/cdp_probe.py）
# ---------------------------------------------------------------------------

# 所有“文本叶子”节点：带文字的最近一层，附设备像素中心点
JS_NODES = r"""
(function () {
  var out = [], dpr = window.devicePixelRatio || 1;
  var all = document.querySelectorAll('*');
  for (var i = 0; i < all.length; i++) {
    var el = all[i];
    var t = (el.textContent || '').replace(/\s+/g, ' ').trim();
    if (!t) continue;
    if (el.children.length) {
      var hasTextChild = false;
      for (var c = 0; c < el.children.length; c++) {
        if ((el.children[c].textContent || '').trim()) { hasTextChild = true; break; }
      }
      if (hasTextChild) continue;
    }
    var r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    out.push({tag: el.tagName.toLowerCase(),
              cls: (el.className || '').toString().slice(0, 60), text: t.slice(0, 120),
              px: [Math.round((r.left + r.width / 2) * dpr),
                   Math.round((r.top + r.height / 2) * dpr)],
              rect: [Math.round(r.left), Math.round(r.top),
                     Math.round(r.width), Math.round(r.height)]});
  }
  return JSON.stringify({route: location.hash, title: document.title, dpr: dpr, nodes: out});
})()
"""

JS_QUIZ = r"""
(function () {
  var t0 = performance.now();
  var card = document.querySelector('.card');
  if (!card) return JSON.stringify({ok: false, reason: '未找到 .card 节点'});
  var title = card.querySelector('.title');
  var typeText = title && title.querySelector('.left') ? title.querySelector('.left').textContent : '';
  var idxText = title && title.querySelector('.right') ? title.querySelector('.right').textContent : '';
  var stemEl = card.querySelector('.con .answer');
  var rows = card.querySelectorAll('.con .choice');
  // 题干要拼成“一份代码、无按钮”的干净文本（S20，2026-12-04 真机）。
  // 带代码块的题在 DOM 里把同一段代码存了两份：
  //   <pre class="hljs">  屏显高亮版。里面有「复制」按钮 <button class="copy-btn">、
  //                       语言标签 <b class="name">java</b>、空的行号 gutter
  //                       <div class="line-numbers-rows">，textContent 会把这些
  //                       全算成文字；
  //   <textarea>          「复制」按钮要用的原文，position:-9999px 藏着。
  // 直接取 textContent 会得到「复制 + 第一份 + java + 第二份」粘在一起的 366 字，
  // 首尾粘成 `}javapublic class Test {`——不是合法代码，模型只能判成“编译错误”。
  function codeText(pre) {
    var near = [pre.nextElementSibling, pre.previousElementSibling];
    for (var n = 0; n < near.length; n++) {
      var el = near[n];
      if (el && el.tagName === 'TEXTAREA' && (el.value || '').trim()) {
        return el.value.trim();
      }
    }
    var clone = pre.cloneNode(true);
    var junk = clone.querySelectorAll(
      'button,.copy-btn,b.name,.line-numbers-rows,.hljs-pre-blank');
    for (var j = 0; j < junk.length; j++) {
      if (junk[j].parentNode) junk[j].parentNode.removeChild(junk[j]);
    }
    return (clone.innerText || clone.textContent || '').trim();
  }
  function collect(node, out) {
    var kids = node.childNodes;
    for (var i = 0; i < kids.length; i++) {
      var kid = kids[i];
      if (kid.nodeType === 3) {                 // 文本节点
        if ((kid.nodeValue || '').trim()) out.push(kid.nodeValue);
        continue;
      }
      if (kid.nodeType !== 1) continue;         // 注释之类一律不看
      var tag = kid.tagName;
      if (tag === 'TEXTAREA' || tag === 'SCRIPT' || tag === 'STYLE') continue;
      if (tag === 'PRE') {
        var code = codeText(kid);
        if (code) out.push(code);
        continue;
      }
      if (tag === 'BR') { out.push('\n'); continue; }
      if (!kid.children.length) {
        if ((kid.textContent || '').trim()) out.push(kid.textContent);
        continue;
      }
      collect(kid, out);
    }
  }
  function stemText(el) {
    if (!el) return '';
    var parts = [];
    collect(el, parts);
    return parts.join('\n').replace(/\n{3,}/g, '\n\n').trim();
  }
  var dpr = window.devicePixelRatio || 1, opts = [];
  for (var i = 0; i < rows.length; i++) {
    var r = rows[i], rc = r.getBoundingClientRect();
    var full = (r.textContent || '').replace(/\s+/g, ' ').trim();
    opts.push({label: (full.match(/^[A-H]/) || [''])[0],
               text: full.replace(/^[A-H][.、:：]?\s*/, ''), raw: full,
               px: [Math.round((rc.left + rc.width / 2) * dpr),
                    Math.round((rc.top + rc.height / 2) * dpr)],
               rect: [Math.round(rc.left), Math.round(rc.top),
                      Math.round(rc.width), Math.round(rc.height)]});
  }
  var vm = card.parentElement && card.parentElement.__vue__;
  return JSON.stringify({
    ok: true, route: location.hash, dpr: dpr,
    type: (typeText || '').trim(), index: (idxText || '').replace(/\s+/g, ''),
    stem: stemText(stemEl),
    stem_raw_len: stemEl ? (stemEl.textContent || '').length : 0,
    options: opts,
    state: vm ? {choiced: JSON.stringify(vm.$data.choicedArr),
                 isTrue: vm.$data.isTrue, showTips: vm.$data.showTips} : null,
    js_ms: Math.round((performance.now() - t0) * 100) / 100
  });
})()
"""


# ---------------------------------------------------------------------------
# 归整：DOM 里有几处“给机器看的”标记，交出去之前要擦掉
# ---------------------------------------------------------------------------

# 题干节点实际是 `<div class="answer">[题目：]借款人…`，方括号是页面自己的标记
STEM_PREFIX_RE = re.compile(r"^\s*[\[【（(]?\s*题目\s*[:：]?\s*[\]】）)]?\s*")

# 选项是 span「A.」+ span「A:正确」两层，探针只剥掉一层，会剩下 `A:正确`。
# 标点必须有：否则 `f(x)` 这种正文会被当成选项字母剥掉。
OPTION_PREFIX_RE = re.compile(r"^[A-Ha-h]\s*[.、:：,，．]\s*")

# 「复制」按钮的文案会跟着 textContent 一起被读出来，粘在代码前面
# （真机 2026-12-04：`复制public class Test {`）。它是 UI，不是题面。
COPY_WORD = "复制"

# 隐藏副本接在第一份后面时，pre 末尾那个语言标签会粘到下一段的代码关键字上
# （真机：`}javapublic class Test {`）。只在“没有空格、紧跟代码关键字”时剥，
# 正常句子里的 `java` / `class` 不动。
GLUED_LANG_RE = re.compile(
    r"^[ \t]*[A-Za-z][A-Za-z0-9+#_.]*(?="
    r"(?:public|class|import|package|private|protected|function|def|const|"
    r"let|var|#include|using|namespace|struct|interface)\b)")

# 折叠重复块的最小行数：两三行重复真有可能就是题面（对比两段代码之类）。
DUP_MIN_LINES = 3
BLANK_LINES_RE = re.compile(r"\n{3,}")


def _strip_copy_word(text):
    """去掉「复制」按钮泄漏的文案：独占一行的、以及粘在行首的。"""
    out = []
    for line in text.split("\n"):
        stripped = line.lstrip()
        if stripped == COPY_WORD:
            continue
        if stripped.startswith(COPY_WORD):
            line = line.replace(COPY_WORD, "", 1)
        out.append(line)
    return "\n".join(out)


def _strip_glued_lang(text):
    """剥掉粘在代码关键字前的语言标签（`javapublic class` → `public class`）。"""
    return "\n".join(GLUED_LANG_RE.sub("", line, count=1)
                     for line in text.split("\n"))


def _collapse_repeated_tail(text):
    """结尾整块重复了前面紧邻的同内容时只留一份。

    真机上同一段代码存了两份（`pre` 的高亮版 + 隐藏 `textarea` 的原文），
    `textContent` 把第二份直接接在第一份后面。这里只认“结尾 N 行 == 紧挨着的
    前 N 行”这一种形状，且 N ≥ 3、内容像代码，才敢删。
    """
    lines = text.split("\n")
    total = len(lines)
    for size in range(total // 2, DUP_MIN_LINES - 1, -1):
        tail = lines[total - size:]
        if tail != lines[total - 2 * size:total - size]:
            continue
        block = "\n".join(tail)
        if any(ch in block for ch in "{};") or "()" in block:
            return "\n".join(lines[:total - size]).rstrip()
    return text


def clean_stem(text):
    """去掉题干开头的 `[题目：]` 标记，以及代码块带出来的 UI 痕迹（S20）。

    带代码块的题在真机 2026-12-04 被读成这样（`_build/s20_live/ai_text.txt`）：

        [题目：]在Java中，以下代码执行时会输出什么？
        复制public class Test { … }
        javapublic class Test { … }

    三段脏东西分别是：「复制」按钮的文案、语言标签 `java` 粘在第二份代码前面、
    以及隐藏 `<textarea>` 里的副本。`JS_QUIZ` 已经按 DOM 结构拼干净了，这里是
    **兜底**：旧版页面或页面改版时，不能让模型自己去猜哪一份才是代码。
    """
    out = STEM_PREFIX_RE.sub("", text or "")
    out = _strip_copy_word(out)
    out = _strip_glued_lang(out)
    out = _collapse_repeated_tail(out)
    return BLANK_LINES_RE.sub("\n\n", out).strip()


def clean_option(text, label=""):
    """选项文字去掉重复的字母前缀（`A.A:正确` → `正确`）。

    最多剥两层：DOM 里就是一个「A.」+ 一个「A:内容」；剥完为空就保留原样，
    免得把只有字母的异常选项整条抹掉。
    """
    out = (text or "").strip()
    for _ in range(2):
        stripped = OPTION_PREFIX_RE.sub("", out, count=1).strip()
        if not stripped or stripped == out:
            break
        out = stripped
    if label and out.upper() == label.upper():
        return (text or "").strip()
    return out


def normalize_quiz(data):
    """把 `quiz()` 读到的结构整理成“人话”，`raw` 原样留着备查。

    真机实测的两处脏数据都在这儿处理：题干带 `[题目：]`、选项文字带重复字母。
    不改 `route` / `index` / `px`：那些是给点击与判页用的，改了反而对不上。
    """
    if not isinstance(data, dict) or not data.get("ok"):
        return data
    out = dict(data)
    out["stem"] = clean_stem(data.get("stem"))
    options = []
    for opt in data.get("options") or []:
        item = dict(opt)
        item["text"] = clean_option(item.get("raw") or item.get("text"),
                                    item.get("label"))
        options.append(item)
    out["options"] = options
    return out


# ---------------------------------------------------------------------------
# 最小 WebSocket 客户端（RFC6455 文本帧，够 CDP 用）
# ---------------------------------------------------------------------------


def http_json(url, timeout=HTTP_TIMEOUT_S):
    """取一个 JSON 端点；绕过系统代理（本地端口走代理会直接失败）。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class WS(object):
    """够用的 WebSocket：只发文本帧、只收文本帧，忽略二进制。"""

    def __init__(self, url, timeout=WS_TIMEOUT_S):
        host_port, path = url[5:].split("/", 1)
        host, port = host_port.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET /%s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n"
               "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n" % (path, host_port, key))
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CdpError("WebSocket 握手失败：连接被关闭")
            resp += chunk
        if b"101" not in resp.split(b"\r\n")[0]:
            raise CdpError("WebSocket 握手失败：%r" % resp.split(b"\r\n")[0])
        self._msg_id = 0

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _send_text(self, text):
        data = text.encode("utf-8")
        frame = bytearray([0x81])
        n = len(data)
        if n < 126:
            frame.append(0x80 | n)
        elif n < 65536:
            frame.append(0x80 | 126)
            frame += struct.pack(">H", n)
        else:
            frame.append(0x80 | 127)
            frame += struct.pack(">Q", n)
        mask = os.urandom(4)
        frame += mask
        frame += bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(frame))

    def _read_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise CdpError("WebSocket 连接已关闭")
            buf += chunk
        return buf

    def _recv_text(self):
        parts = []
        while True:
            b1, b2 = self._read_exact(2)
            fin = b1 & 0x80
            opcode = b1 & 0x0F
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            payload = self._read_exact(length) if length else b""
            if opcode == 0x8:
                raise CdpError("对端关闭了 CDP 连接")
            if opcode == 0x9:                       # ping -> pong
                self.sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
                continue
            if opcode in (0x1, 0x0):
                parts.append(payload)
                if fin:
                    return b"".join(parts).decode("utf-8", "replace")

    def evaluate(self, expr, cmd_api=False):
        """执行 JS 并取回值（`returnByValue`）。"""
        self._msg_id += 1
        my_id = self._msg_id
        self._send_text(json.dumps({
            "id": my_id, "method": "Runtime.evaluate",
            "params": {"expression": expr, "returnByValue": True,
                       "awaitPromise": False, "includeCommandLineAPI": cmd_api},
        }))
        while True:
            msg = json.loads(self._recv_text())
            if msg.get("id") != my_id:
                continue
            if "error" in msg:
                raise CdpError("CDP 报错：%s" % msg["error"])
            return msg["result"]["result"].get("value")

    def eval_json(self, expr, cmd_api=False):
        raw = self.evaluate(expr, cmd_api)
        return json.loads(raw) if raw else None


# ---------------------------------------------------------------------------
# 生产用的会话
# ---------------------------------------------------------------------------

RETRY_ERRORS = (CdpError, RuntimeError, OSError, ValueError, KeyError, TypeError)


class Cdp(object):
    """一次 CDP 会话：负责 forward、选页、求值，退出时清理映射。"""

    def __init__(self, adb=None, hooks=None, want=None, port=None,
                 run=None, http=None, ws_factory=None, clock=None,
                 package=None):
        self.adb = adb
        self.hooks = hooks if hooks is not None else NULL_HOOKS
        self.want = want
        # 目标 App 的包名：`/proc/net/unix` 里有多条调试 socket 时按它认领 pid。
        # 为空就退回旧行为（取最后一个），诊断脚本不必知道包名。
        self.package = (package or "").strip()
        self._fixed_port = port               # 指定端口（诊断用）；None 则按 pid 现算
        self.port = None                      # 当前这次连接实际用的端口
        self.page = None
        self.ws = None
        self.socket = None                    # 当前连接的 socket 名
        self.pid = None
        self._forwarded = False
        self._run = run if run is not None else self._default_run
        self._http = http if http is not None else http_json
        self._ws_factory = ws_factory if ws_factory is not None else WS
        self._clock = clock if clock is not None else time.monotonic

    # ------------------------------------------------------------------
    def log(self, message):
        emit(self.hooks, "on_log", message)

    def _default_run(self, args):
        """走 AdbService 的统一包装（它抛 AdbError，这里转成 CdpError）。"""
        adb = self.adb
        if adb is None:
            raise CdpError("没有 adb 服务，走不了 CDP。")
        try:
            return adb._run(adb._device_args() + list(args))
        except AdbError as e:
            raise CdpError(str(e))

    def run(self, args):
        try:
            return self._run(list(args))
        except CdpError:
            raise
        except AdbError as e:
            raise CdpError(str(e))
        except OSError as e:
            raise CdpError("无法执行 adb：%s" % e)

    # ------------------------------------------------------------------
    def discover(self):
        """返回 WebView 调试 socket 的 `(名字, pid)`；一条都没有时抛 `CdpError`。"""
        text = self.run(["shell", "cat", "/proc/net/unix"]) or ""
        hit = self.pick_socket(text)
        if hit is None:
            raise CdpError("没发现 %s（目标 App 没开 WebView 调试）。"
                           % SOCKET_HINT)
        return hit

    def _package_of(self, pid):
        """读 `/proc/<pid>/cmdline` 认领进程名；读不到（老系统 / 权限）返回空串。"""
        try:
            return process_name(
                self.run(["shell", "cat", "/proc/%s/cmdline" % pid]))
        except CdpError:
            return ""

    def pick_socket(self, text):
        """从 `/proc/net/unix` 的输出里挑一条 socket。

        给了 `package` 就按进程名认领（**从新到旧**扫，同一 App 有多个取最新的）；
        一条都认不出（cmdline 读不到）才退回“取最后一个”——旧行为，宁可选错也
        比整条 CDP 断掉强。能认出别的 App 却不匹配时直接报错：连到别人的页面
        只会让每题都白回退一次 OCR。
        """
        found = parse_sockets(text)
        if not found:
            return None
        if not self.package:
            return found[-1]
        labels = []
        for name, pid in reversed(found):
            label = self._package_of(pid)
            labels.append((pid, label))
            if label == self.package:
                return name, pid
        if any(label for _pid, label in labels):
            raise CdpError(
                "没发现「%s」的 WebView 调试 socket（现有：%s）。"
                % (self.package,
                   "、".join("%s=%s" % (pid, label or "?")
                            for pid, label in labels)))
        return found[-1]

    def open(self):
        """发现 socket → 建 forward → 选页 → 连 WebSocket。"""
        if self.ws is not None:
            self.close()
        name, pid = self.discover()
        port = self._fixed_port or port_for_pid(pid)
        self.run(["forward", "tcp:%d" % port, "localabstract:%s" % name])
        self.socket, self.pid, self.port = name, pid, port
        self._forwarded = True
        base = "http://127.0.0.1:%d" % port
        try:
            self.page = pick_page(self._http(base + "/json/list"), self.want)
            self.ws = self._ws_factory(self.page["webSocketDebuggerUrl"])
        except CdpError:
            self.close()
            raise
        except RETRY_ERRORS as e:
            self.close()
            raise CdpError("CDP 连不上 tcp:%d：%s" % (port, e))
        self.log("CDP 已连上：%s (pid %s, tcp:%d) %s"
                 % (name, pid, port, (self.page.get("url") or "")[:80]))
        return True

    def close(self):
        """关连接并撤掉 forward；可重复调用。"""
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:                   # noqa: BLE001 —— 收尾不许抛
                pass
            self.ws = None
        if self._forwarded and self.port is not None:
            try:
                self._run(["forward", "--remove", "tcp:%d" % self.port])
            except Exception as e:              # noqa: BLE001 —— 映射可能已消失
                self.log("撤销 tcp:%d 的转发失败（可忽略）：%s" % (self.port, e))
            self._forwarded = False
        self.socket = None
        self.port = None
        self.page = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    # ------------------------------------------------------------------
    def _read(self, what, action, quiet=False):
        """跑一次取值；失败先重连再试一遍（App 重启后 pid 会变）。

        `quiet` 关掉每次的耗时日志：简答题是 0.4s 轮询一次（`core/essay.py`），
        一行一次会把界面日志刷满，真正有信息量的那几行反被埋掉。
        """
        last = None
        for attempt in range(1, READ_RETRIES + 1):
            if self.ws is None:
                self.open()
            started = self._clock()
            try:
                data = action(self.ws)
            except CdpError as e:
                last = e
            except RETRY_ERRORS as e:
                last = CdpError(str(e))
            else:
                if not quiet:
                    self.log("CDP 读%s：%.0f ms"
                             % (what, (self._clock() - started) * 1000))
                return data
            self.close()
            if attempt < READ_RETRIES:
                self.log("CDP 读%s失败（%s），重连一次。" % (what, last))
        raise CdpError("CDP 读%s失败：%s" % (what, last))

    def quiz(self):
        """读答题页结构：`{ok, type, index, stem, options, route, ...}`。

        返回值已过 `normalize_quiz()`：题干去 `[题目：]`、选项文字去重复字母；
        `options[i]["raw"]` 保留页面原文，`px` 一个字都没动。
        """
        return normalize_quiz(
            self._read("答题页", lambda ws: ws.eval_json(JS_QUIZ)))

    def nodes(self):
        """读当前页所有文本叶子：`{route, title, dpr, nodes}`。"""
        return self._read("页面", lambda ws: ws.eval_json(JS_NODES))

    def evaluate(self, expr, cmd_api=False):
        """执行任意 JS（诊断用，返回字符串）。

        与 `quiz()` / `nodes()` 的差别是不打每次的耗时日志：简答题的轮询
        全走这里，一次一行会把日志刷满（失败仍然会打）。
        """
        return self._read("表达式", lambda ws: ws.evaluate(expr, cmd_api),
                          quiet=True)


# ---------------------------------------------------------------------------
# 回退
# ---------------------------------------------------------------------------


def _note(cdp, spine, message):
    hooks = getattr(cdp, "hooks", None) or getattr(spine, "hooks", None)
    emit(hooks if hooks is not None else NULL_HOOKS, "on_log", message)


def read_quiz(cdp=None, spine=None):
    """先试 CDP 读答题页，**传输失败**就回退经典 OCR。

    返回 `(source, data)`：

    - `("cdp", dict)`：CDP 答上来了。`dict["ok"]` 为 False 表示当前这页压根
      不是答题页（比如停在仪表盘），这不是通道故障，别拿 OCR 去重试；
    - `("ocr", lines)`：CDP 不可用（没开调试/端口不通/断连两次），已用
      `spine.wait_page()` 取了一屏 OCR 行；
    - `("none", None)`：两条通道都没拿到（没给 spine）。
    """
    if cdp is not None:
        try:
            data = cdp.quiz()
        except CdpError as e:
            _note(cdp, spine, "CDP 不可用（%s），回退 OCR。" % e)
        else:
            if data is not None:
                return "cdp", data
            _note(cdp, spine, "CDP 没返回数据，回退 OCR。")
    if spine is None:
        return "none", None
    _frame, lines = spine.wait_page()
    return "ocr", lines
