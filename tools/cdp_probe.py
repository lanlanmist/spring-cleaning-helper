# -*- coding: utf-8 -*-
"""WebView DOM 探针：绕过 OCR，直接从手机内嵌 H5 页面读文本与坐标。

背景：大扫除小助手操作的目标 App 是「本地 H5 微应用」（Vue 2 + WebView），
uiautomator dump 拿到的无障碍树是空的（WebView 带 NAF="true"），但它的
WebView 开着 CDP 调试端口，可以经由

    adb forward tcp:<port> localabstract:webview_devtools_remote_<pid>

用 Chrome DevTools Protocol 直接读取 DOM：题干、选项文字、每个选项的设备像素
坐标一次拿全，单次约 10ms（OCR 通道约 1300ms）。

本脚本只是诊断工具，不参与生产流程（automation.py 仍走 OCR）。

用法：
    python tools/cdp_probe.py                # 读当前页文本叶子（默认 text 模式）
    python tools/cdp_probe.py quiz           # 按答题页结构解析（题型/题号/题干/选项）
    python tools/cdp_probe.py structure      # 追溯题干节点向上的祖先链与点击监听
    python tools/cdp_probe.py vue            # 翻 Vue 组件实例里的题目相关数据
    python tools/cdp_probe.py quiz -o a.json # 结果写入文件（默认打印到 stdout）

依赖：仅标准库（自带最小 WebSocket 客户端），需要 adb 可执行文件。

实测观察（2026-11，目标 App 侧事实，仅供日后接入时参考）：
    * 微应用路径 microApp/<id>/szjnXxqh/index.html，hash 路由区分页面：
      #/home/dailyExercises 答题页，#/home/dailyAnswerRes 结果页；
    * 答题页结构固定：.card > .title(题型 + 题号/总数) 与 .con >
      .answer(题干) + .choice×N（span「A.」+ span「A:内容」，判断题 2 项、单选 4 项）；
    * 提交/下一题/完成 都在右上角同一位置 (930,195)，cls="btn btn_r"，
      只换文字；标签页上并无「提交」字样；
    * 判分页在同一路由下多出「答案解析」区：正确答案字母、
      「选项A：正确。…」解析文本、「反馈」按钮（van-button）；
    * .card_part.__vue__ 的 choicedArr 在答题时不更新，不可当作选中状态；
    * 单次读取（全部文本叶子 + 题目结构）实测 13~34ms，而 OCR 通道
      截图+抹除+识别约 1.3s，且会把 hwclock 误识为 Jhwclock。
"""

import argparse
import base64
import json
import os
import socket
import struct
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PORT = 9222
SOCKET_HINT = "webview_devtools_remote"

# ---------------------------------------------------------------------------
# adb 侧：发现调试 socket 并建立端口转发
# ---------------------------------------------------------------------------


def find_adb():
    """优先用仓库自带的 adb，其次回退到 PATH 里的 adb。"""
    local = os.path.join(ROOT, "adb", "adb.exe")
    return local if os.path.isfile(local) else "adb"


def adb_run(args, serial=None, timeout=15):
    cmd = [find_adb()]
    if serial:
        cmd += ["-s", serial]
    cmd += args
    try:
        proc = __import__("subprocess").run(cmd, capture_output=True, timeout=timeout)
    except OSError as exc:
        raise SystemExit("无法执行 adb：%s" % exc)
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), \
        proc.stderr.decode("utf-8", "replace")


def discover_socket(serial=None):
    """返回 (socket 名, pid)。用 /proc/net/unix 列出的名字形如
    @webview_devtools_remote_31634，末尾是进程 pid。"""
    code, out, err = adb_run(["shell", "cat", "/proc/net/unix"], serial)
    if code != 0:
        raise SystemExit("读取 /proc/net/unix 失败：%s" % (err or out).strip())
    names = []
    for line in out.splitlines():
        idx = line.find(SOCKET_HINT)
        if idx >= 0:
            names.append(line[idx:].strip())
    if not names:
        raise SystemExit("没有发现 %s（目标 App 未开 WebView 调试）" % SOCKET_HINT)
    name = names[-1]
    pid = name.rsplit("_", 1)[-1]
    return name, pid


def ensure_forward(serial=None, port=DEFAULT_PORT, verbose=True):
    """建立 adb forward；返回 (socket 名, url 前缀)。重复执行是安全的。"""
    name, pid = discover_socket(serial)
    code, out, err = adb_run(["forward", "tcp:%d" % port, "localabstract:%s" % name], serial)
    if code != 0:
        raise SystemExit("adb forward 失败：%s" % (err or out).strip())
    if verbose:
        print("socket: %s (pid %s) -> tcp:%d" % (name, pid, port))
    return name, "http://127.0.0.1:%d" % port


# ---------------------------------------------------------------------------
# 最小 WebSocket 客户端（RFC6455 文本帧，够 CDP 用）
# ---------------------------------------------------------------------------


def http_json(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


class WS(object):
    def __init__(self, url, timeout=10):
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
                raise RuntimeError("WebSocket 握手失败：连接被关闭")
            resp += chunk
        if b"101" not in resp.split(b"\r\n")[0]:
            raise RuntimeError("WebSocket 握手失败：%r" % resp.split(b"\r\n")[0])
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
                raise RuntimeError("WebSocket 连接已关闭")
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
                raise RuntimeError("对端关闭了 CDP 连接")
            if opcode == 0x9:  # ping -> pong
                self.sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
                continue
            if opcode in (0x1, 0x0):
                parts.append(payload)
                if fin:
                    return b"".join(parts).decode("utf-8", "replace")

    def evaluate(self, expr, cmd_api=False):
        """执行 JS 并取回值（returnByValue）。"""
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
                raise RuntimeError("CDP 报错：%s" % msg["error"])
            return msg["result"]["result"].get("value")

    def eval_json(self, expr, cmd_api=False):
        raw = self.evaluate(expr, cmd_api)
        return json.loads(raw) if raw else None


# ---------------------------------------------------------------------------
# 目标页面选择
# ---------------------------------------------------------------------------


def pick_page(base_url, want=None):
    """want 为空时优先可见页面；否则按 url/hash 子串匹配。"""
    pages = [p for p in http_json(base_url + "/json/list") if p.get("type") == "page"]
    if not pages:
        raise SystemExit("没有可用的 CDP page 目标")
    if want:
        hit = [p for p in pages if want in p.get("url", "")]
        if not hit:
            raise SystemExit("没有匹配 %r 的页面，现有：%s"
                             % (want, [p.get("url") for p in pages]))
        return hit[0]
    pages.sort(key=lambda p: '"visible":true' not in p.get("description", ""))
    return pages[0]


# ---------------------------------------------------------------------------
# 取值表达式
# ---------------------------------------------------------------------------

# 所有"文本叶子"节点：带文字的最近一层，附设备像素中心点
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
    stem: stemEl ? (stemEl.textContent || '').trim() : '',
    options: opts,
    state: vm ? {choiced: JSON.stringify(vm.$data.choicedArr),
                 isTrue: vm.$data.isTrue, showTips: vm.$data.showTips} : null,
    js_ms: Math.round((performance.now() - t0) * 100) / 100
  });
})()
"""

JS_STRUCT = r"""
(function () {
  var out = {route: location.hash, chains: []}, els = document.querySelectorAll('*'), target = null;
  for (var i = 0; i < els.length; i++) {
    var t = (els[i].textContent || '').trim();
    if (t && els[i].children.length === 0) { target = els[i]; break; }
  }
  var node = target;
  for (var depth = 0; node && depth < 6; depth++) {
    var r = node.getBoundingClientRect(), info = {
      depth: depth, tag: node.tagName.toLowerCase(),
      cls: (node.className || '').toString().slice(0, 80),
      rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
      listeners: [], html_head: ''};
    try {
      var ls = (typeof getEventListeners === 'function') ? getEventListeners(node) : {};
      for (var k in ls) info.listeners.push(k + 'x' + ls[k].length);
    } catch (e) { info.listeners.push('n/a'); }
    if (depth <= 2) info.html_head = node.outerHTML.replace(/\s+/g, ' ').slice(0, 400);
    out.chains.push(info);
    node = node.parentElement;
  }
  return JSON.stringify(out);
})()
"""

JS_VUE = r"""
(function () {
  var out = {route: location.hash, hits: []}, els = document.querySelectorAll('*');
  for (var i = 0; i < els.length; i++) {
    var vm = els[i].__vue__;
    if (!vm || !vm.$data) continue;
    var keys = Object.keys(vm.$data);
    var interesting = keys.filter(function (k) {
      return /question|quiz|answer|option|topic|item|list/i.test(k);
    });
    if (!interesting.length) continue;
    var sample = {};
    interesting.slice(0, 6).forEach(function (k) {
      try { sample[k] = JSON.stringify(vm.$data[k]).slice(0, 900); } catch (e) { sample[k] = 'ERR'; }
    });
    out.hits.push({tag: els[i].tagName.toLowerCase(),
                   cls: (els[i].className || '').toString().slice(0, 60),
                   keys: keys.slice(0, 40), sample: sample});
    if (out.hits.length >= 4) break;
  }
  return JSON.stringify(out);
})()
"""

MODES = {"text": JS_NODES, "quiz": JS_QUIZ, "structure": JS_STRUCT, "vue": JS_VUE}


# ---------------------------------------------------------------------------
# 对外接口（供临时脚本复用）
# ---------------------------------------------------------------------------


class Session(object):
    """一次 CDP 会话：负责 forward、选页、求值。"""

    def __init__(self, serial=None, port=DEFAULT_PORT, want=None, verbose=True):
        self.port = port
        ensure_forward(serial, port, verbose=verbose)
        self.base = "http://127.0.0.1:%d" % port
        self.page = pick_page(self.base, want)
        self.ws = WS(self.page["webSocketDebuggerUrl"])

    def close(self):
        self.ws.close()

    def nodes(self):
        return self.ws.eval_json(JS_NODES)

    def quiz(self):
        return self.ws.eval_json(JS_QUIZ)

    def evaluate(self, expr, cmd_api=False):
        return self.ws.evaluate(expr, cmd_api)


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(description="WebView DOM 探针（只读诊断）")
    parser.add_argument("mode", nargs="?", default="text", choices=sorted(MODES),
                        help="取值模式，默认 text")
    parser.add_argument("-o", "--out", help="结果写入该 JSON 文件，否则打印到 stdout")
    parser.add_argument("-s", "--serial", help="adb 设备序列号（多设备时指定）")
    parser.add_argument("-p", "--port", type=int, default=DEFAULT_PORT, help="本地转发端口")
    parser.add_argument("-t", "--target", help="按 URL 子串挑选页面，如 szjnXxqh")
    parser.add_argument("--no-forward", action="store_true", help="跳过 adb forward（已手工建立时）")
    args = parser.parse_args()

    if args.no_forward:
        base = "http://127.0.0.1:%d" % args.port
        page = pick_page(base, args.target)
    else:
        ensure_forward(args.serial, args.port)
        base = "http://127.0.0.1:%d" % args.port
        page = pick_page(base, args.target)

    ws = WS(page["webSocketDebuggerUrl"])
    t0 = time.time()
    data = ws.eval_json(MODES[args.mode], cmd_api=(args.mode == "structure"))
    elapsed = (time.time() - t0) * 1000
    ws.close()

    if args.mode == "text":
        data = dict(data, page_url=page["url"], elapsed_ms=round(elapsed, 1))
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("written: %s (%.0f ms)" % (args.out, elapsed))
    else:
        sys.stdout.write(text + "\n")


if __name__ == "__main__":
    main()
