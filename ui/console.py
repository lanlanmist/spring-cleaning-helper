# -*- coding: utf-8 -*-
"""控制台镜像（V4 S6b-6）：终端里看到什么，日志页就有什么。

三件事：

1. **中文不乱码**：Windows 控制台默认 GBK，而 Qt / WebEngine / Python 的
   输出里有 UTF-8 才写得下的字。`prepare_console()` 把代码页切到 65001
   并把两个流的编码统一成 UTF-8——两边口径一致，终端不再出现
   `鐔勫睆` 这种“UTF-8 字节被按 GBK 读”的乱码。
2. **噪音不过目**：WebEngine 打开 AI 页会例行抱怨
   “The resource … was preloaded using link preload …”，一次十几行，每切
   一次页刷一遍。这类行**终端与日志页都不写**，真错误照旧。
3. **日志页与终端一致**：以前日志页只收各模型自己 `_note()` 的那几句，
   看着像“过于精简”。这里把两个流都镜像过去——`print()`、QML 告警、
   WebEngine 的 `js:` 全进日志页（噪音已滤掉）。

Chromium 的 `js:` 走**原生 fd 2**，只换 `sys.stderr` 拦不住，所以
`install()` 还把 fd 2 接到一根管道上按行转发——这是在 Python 侧过滤
C++ 日志的唯一办法（S6b-6 真机确认：只换 `sys.stderr` 时 `js:` 照旧刷屏）。

线程：写入方可能是 Qt 内部线程或工作线程，而 `LogModel` 只在 GUI 线程改，
转发一律走 `_Relay` 的 Qt 信号排队。
"""

import os
import sys
import threading

from PySide6.QtCore import QObject, Signal

# 打开 AI 页时 Chromium 的例行抱怨：资源预加载了但没用上。判据用标志串而
# 不是整行——URL 与文件名每次都变，整行匹配等于没滤。
NOISE_MARKERS = (
    "was preloaded using link preload",
    "Please make sure it has an appropriate `as` value",
)

_INSTALLED = {}          # {"relay": ..., "stdout": ..., "stderr": ...} 防重复安装

# 原生管道里攒着的半行上限：没有换行的二进制垃圾不能无限涨
_MAX_PENDING = 64 * 1024


def is_noise(text):
    """这一行是不是 WebEngine 的预加载抱怨。"""
    return any(marker in text for marker in NOISE_MARKERS)


def prepare_console():
    """Windows 控制台切到 UTF-8，两个流也统一 UTF-8。返回是否动了代码页。"""
    changed = False
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            changed = bool(kernel32.SetConsoleOutputCP(65001))
            kernel32.SetConsoleCP(65001)
        except Exception:                      # noqa: BLE001 —— pythonw 没有控制台
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                      # noqa: BLE001 —— 已被换过的流
            pass
    return changed


class _Relay(QObject):
    """任意线程 → GUI 线程的一条日志。"""

    message = Signal(str)

    def __init__(self, logs):
        super().__init__()
        self.message.connect(logs.append)

    def __call__(self, text):
        try:
            self.message.emit(text)
        except RuntimeError:                   # 收尾时 QObject 已释放
            pass


class Tee:
    """把写进来的文本按行转发给 relay，同时照写原流。

    `__getattr__` 把 `isatty` / `fileno` / `encoding` / `buffer` 透传下去：
    Qt 与 logging 都会探这些属性，缺一个就报 “not a real file”。
    """

    def __init__(self, stream, relay):
        self._stream = stream
        self._relay = relay
        self._pending = ""
        self._lock = threading.Lock()

    # ---- 写 ----
    def write(self, text):
        if not isinstance(text, str):          # print(bytes) 之类
            text = str(text)
        with self._lock:
            self._pending += text
            lines = self._pending.split("\n")
            self._pending = lines.pop()
        for line in lines:
            self._emit(line + "\n")
        return len(text)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        with self._lock:
            rest, self._pending = self._pending, ""
        if rest:
            self._emit(rest)
        try:
            self._stream.flush()
        except Exception:                      # noqa: BLE001
            pass

    def _emit(self, line):
        """一行：噪音两边都不写，其余照写原流并转日志页。

        按行拼回去而不是原样透写，就是为了把 Chromium 的预加载抱怨从
        **终端**也拿掉——它一共就那几句，写在终端里只是刷屏。
        """
        body = line.rstrip("\r\n")
        if is_noise(body):
            return
        try:
            self._stream.write(line)
        except Exception:                      # noqa: BLE001 —— 控制台没了
            pass
        if body.strip():                       # 纯空白不进日志页
            self._relay(body)

    # ---- 透传 ----
    def __getattr__(self, name):
        return getattr(self._stream, name)


def _pump_native(read_fd, sink_fd, relay):
    """原生 fd 的读循环：按行解码 → 写回终端 → 转日志页（滤噪音）。

    写回失败只丢那一行、**绝不退出**：读端一没，管道就没人排（64KB 满了
    之后任何写 fd 2 的线程都会永久阻塞，包括 GUI 线程里打的 Qt 告警）——
    用户看到的就是“窗口未响应”。没有控制台的手柄（pythonw 启动）一定会
    走到这条路，所以失败只把 `alive` 置 False，日志页照旧收。
    """
    buffer = b""
    alive = True
    while True:
        try:
            chunk = os.read(read_fd, 4096)
        except OSError:
            return
        if not chunk:                          # 管道关闭（进程收尾）
            return
        buffer += chunk
        if len(buffer) > _MAX_PENDING:         # 一行都没有的二进制垃圾
            buffer = buffer[-_MAX_PENDING:]
        while b"\n" in buffer:
            raw, buffer = buffer.split(b"\n", 1)
            text = raw.decode("utf-8", "replace").rstrip("\r")
            if is_noise(text):
                continue                       # 终端与日志页都不写
            if alive:
                try:
                    os.write(sink_fd, (text + "\n").encode("utf-8", "replace"))
                except OSError:
                    alive = False
            if text.strip():
                relay(text)


def redirect_fd(fd, relay):
    """把原生 fd（2=stderr）接到管道上：过滤后写回原处，并转发日志页。

    写回用原 fd 的副本，所以终端上看到的东西与以前一模一样（只是干净了）。
    """
    saved = os.dup(fd)
    read_fd, write_fd = os.pipe()
    os.dup2(write_fd, fd)
    os.close(write_fd)
    thread = threading.Thread(target=_pump_native,
                              args=(read_fd, saved, relay),
                              name="qt-console-fd", daemon=True)
    thread.start()
    return thread


def install(logs, native=True):
    """接管控制台。返回 relay（可当 `note()` 用）。

    `native=True` 才接原生 fd 2：测试里关掉，免得把测试运行器的 stderr
    也接走。重复调用只装一次。
    """
    prepare_console()
    if _INSTALLED:
        return _INSTALLED["relay"]

    relay = _Relay(logs)
    out = Tee(sys.stdout, relay)
    err = Tee(sys.stderr, relay)
    sys.stdout = out
    sys.stderr = err
    _INSTALLED.update(relay=relay, stdout=out, stderr=err)

    # 只接 stderr：stdout 是 Python 的 print，Tee 已经覆盖；而 Chromium 的
    # `js:` 直接写 fd 2，只有换掉文件描述符才拦得住。
    if native and os.name == "nt":
        try:
            _INSTALLED["fd"] = redirect_fd(2, relay)
        except OSError:
            pass
    return relay


def is_installed():
    return bool(_INSTALLED)


def uninstall():
    """恢复两个流（测试与收尾用）。原生 fd 不还原：管道线程收尾即可。"""
    if not _INSTALLED:
        return
    for name in ("stdout", "stderr"):
        tee = _INSTALLED.get(name)
        if tee is not None and getattr(sys, name) is tee:
            setattr(sys, name, tee._stream)
    _INSTALLED.clear()
