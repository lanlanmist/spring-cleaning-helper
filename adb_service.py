"""adb 封装服务：设备发现、分辨率查询、快速截图、模拟点击。

adb 可执行文件查找顺序：项目内 adb/adb.exe -> 系统 PATH。
所有命令均通过 subprocess 调用，统一超时并抛出 AdbError。
"""

import io
import os
import re
import shutil
import subprocess

import numpy as np
from PIL import Image

from config import ADB_DIR, ADB_TIMEOUT


class AdbError(Exception):
    """adb 调用失败（找不到可执行文件 / 超时 / 返回非零 / 输出异常）。"""


def find_adb():
    """按优先级查找 adb 可执行文件，找不到返回 None。"""
    local = os.path.join(ADB_DIR, "adb.exe")
    if os.path.isfile(local):
        return local
    return shutil.which("adb")


def find_scrcpy():
    """按优先级查找 scrcpy 可执行文件，找不到返回 None。"""
    local = os.path.join(ADB_DIR, "scrcpy.exe")
    if os.path.isfile(local):
        return local
    return shutil.which("scrcpy")


class AdbService:
    def __init__(self):
        self.adb_path = find_adb()
        self.scrcpy_path = find_scrcpy()
        self.serial = None
        self._scrcpy_proc = None

    # ------------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------------
    def ensure_adb(self):
        if not self.adb_path:
            raise AdbError("未找到 adb：请把 scrcpy 目录中的 adb.exe、"
                           "AdbWinApi.dll、AdbWinUsbApi.dll 复制到项目 adb/ 目录，"
                           "或将 adb 加入系统 PATH。")

    def _run(self, args, binary=False, timeout=None):
        """执行 adb 命令，返回 stdout（binary=True 时为 bytes，否则为 str）。

        `timeout` 不给就用全局 `ADB_TIMEOUT`；起跑日志里那些“拿不到就算了”的
        查询（如读 App 显示名）会传一个更短的，免得拖慢启动。
        """
        self.ensure_adb()
        cmd = [self.adb_path] + args
        limit = ADB_TIMEOUT if timeout is None else timeout
        try:
            proc = subprocess.run(
                cmd, capture_output=True, timeout=limit,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            raise AdbError(f"adb 命令超时({limit}s)：{' '.join(args[:3])}...")
        except OSError as e:
            raise AdbError(f"adb 无法执行：{e}")

        if proc.returncode != 0:
            stderr = proc.stderr.decode("utf-8", "ignore").strip()
            raise AdbError(f"adb 返回错误：{stderr or proc.returncode}")

        if binary:
            return proc.stdout
        return proc.stdout.decode("utf-8", "ignore")

    def _device_args(self):
        if not self.serial:
            raise AdbError("尚未选择设备，请先刷新并连接设备。")
        return ["-s", self.serial]

    # ------------------------------------------------------------------
    # 设备信息
    # ------------------------------------------------------------------
    def list_devices(self):
        """返回 [(serial, model), ...]，仅包含处于 device 状态的设备。"""
        out = self._run(["devices", "-l"])
        devices = []
        for line in out.splitlines()[1:]:
            tokens = line.split()
            if len(tokens) < 2 or tokens[1] != "device":
                continue
            serial = tokens[0]
            m = re.search(r"model:(\S+)", line)
            model = m.group(1) if m else "未知机型"
            devices.append((serial, model))
        return devices

    def get_resolution(self):
        """返回设备物理分辨率 (width, height)。"""
        out = self._run(self._device_args() + ["shell", "wm", "size"])
        m = re.search(r"(\d+)x(\d+)", out)
        if not m:
            raise AdbError(f"无法解析分辨率：{out.strip()}")
        return int(m.group(1)), int(m.group(2))

    def get_density(self):
        """返回像素密度，解析失败返回 None。"""
        out = self._run(self._device_args() + ["shell", "wm", "density"])
        m = re.search(r"(\d+)", out)
        return int(m.group(1)) if m else None

    def get_model(self, serial=None):
        """机型名（给人看的）；一个都读不到返回空串。

        `adb devices -l` 里的 model 是 `ro.product.model`（本机是 PCT_AL10），
        那是内部型号，不是用户认得的机型；`ro.config.marketing_name` 才是
        “HONOR V20”这种对外名称（2026-12-01 真机取证）。三个键按这个顺序退。

        `serial` 给了就查那一台（刷新列表时还没选定设备，不能靠 `self.serial`；
        也不该为了读一次型号去改共享的 `self.serial`——别的线程正拿它跑命令）。
        """
        args = ["-s", serial] if serial else self._device_args()
        out = self._run(args + ["shell", "getprop"])
        values = {}
        for line in out.splitlines():
            m = re.match(r"\[([^\]]+)\]:\s*\[(.*)\]", line)
            if m:
                values[m.group(1)] = m.group(2).strip()
        for key in ("ro.config.marketing_name", "ro.product.marketname",
                    "ro.product.model"):
            name = values.get(key, "")
            if name:
                return name
        return ""

    def foreground_package(self):
        """当前前台应用的包名；读不到返回空串。

        `dumpsys window` 里 `mCurrentFocus=Window{... u0 pkg/act}` 是 8~12 的
        写法，部分 ROM 只给 `mFocusedApp`，两个都认。超能模式的“获取当前
        前台软件包名”与桌面 App 用的是同一份数据。
        """
        out = self._run(self._device_args() + ["shell", "dumpsys", "window"])
        for line in out.splitlines():
            if "mCurrentFocus" not in line and "mFocusedApp" not in line:
                continue
            m = re.search(r"([A-Za-z][\w.]*)/[\w.$]+", line)
            if m and "." in m.group(1):
                return m.group(1)
        return ""

    def reconnect(self):
        """重新握手一次（断线自愈用，S8）。

        先试 `adb reconnect offline`——设备卡在 offline（USB 重新插拔、服务
        刚重启、被另一台顶掉）时只有它能把设备拉回来；没有 offline 设备时
        adb 会报错，这时再按 serial 重连一次。两条都失败就把 `AdbError` 抛给
        调用方，由重连循环下一轮再试（这里不做任何等待）。
        """
        try:
            self._run(["reconnect", "offline"])
            return
        except AdbError:
            pass
        self._run(self._device_args() + ["reconnect"])

    # ------------------------------------------------------------------
    # 截图与操作
    # ------------------------------------------------------------------
    def screencap(self):
        """全屏截图，返回 RGB 顺序的 numpy 数组。"""
        data = self._run(self._device_args() + ["exec-out", "screencap", "-p"],
                         binary=True)
        if not data:
            raise AdbError("截图返回为空，请检查设备连接。")
        try:
            img = Image.open(io.BytesIO(data)).convert("RGB")
        except (OSError, ValueError):
            raise AdbError("截图数据解码失败。")
        return np.array(img)

    def tap(self, x, y):
        """在设备坐标 (x, y) 处模拟点击。"""
        self._run(self._device_args() + ["shell", "input", "tap",
                                         str(int(x)), str(int(y))])

    def swipe(self, x1, y1, x2, y2, duration_ms=400):
        """从 (x1, y1) 滑动到 (x2, y2)。向上滑（y2<y1）使页面下滚。"""
        self._run(self._device_args() +
                  ["shell", "input", "swipe", str(int(x1)), str(int(y1)),
                   str(int(x2)), str(int(y2)), str(int(duration_ms))])

    # ------------------------------------------------------------------
    # 连接后设备设置（具体做什么由界面勾选项决定）
    # ------------------------------------------------------------------
    def apply_shell_steps(self, steps):
        """逐项执行 (描述, 参数列表) 形式的 adb shell 设置。

        单项失败不阻断，返回 [(描述, 错误信息或 None), ...] 由调用方记日志。
        """
        results = []
        for desc, args in steps:
            try:
                self._run(self._device_args() + list(args))
                results.append((desc, None))
            except AdbError as e:
                results.append((desc, str(e)))
        return results

    # ------------------------------------------------------------------
    # scrcpy 镜像（连接后自动启动）
    # ------------------------------------------------------------------
    def scrcpy_running(self):
        """本实例起的 scrcpy 是否还活着（用户把窗口关掉后为 False）。"""
        return bool(self._scrcpy_proc and self._scrcpy_proc.poll() is None)

    def scrcpy_sessions(self):
        """设备端活跃的 scrcpy 会话（`@scrcpy_<scid>` 抽象套接字，去重）。

        scrcpy 服务端在设备上建若干 `@scrcpy_<scid>` 抽象套接字，会话一结束
        就消失——S6b-6 真机实测：桌面 3 个窗口 ↔ 3 个 scid，新起一个变 4、
        收掉回 3，不残留。这是唯一能**跨进程**认出“桌面上已经挂着镜像窗口”
        的判据：Windows 侧按 scrcpy.exe 数只能得总数，分不清是哪台设备、
        更分不清是不是本进程起的。

        查询失败一律返回空列表：宁可多开一个窗口，也不要卡住连接。
        """
        try:
            text = self._run(self._device_args()
                             + ["shell", "cat", "/proc/net/unix"])
        except AdbError:
            return []
        found = []
        for line in text.splitlines():
            name = line.rsplit(" ", 1)[-1].strip()
            if name.startswith("@scrcpy_") and name not in found:
                found.append(name)
        return found

    def launch_scrcpy(self, extra_args=()):
        """后台启动 scrcpy 镜像；参数由调用方按界面勾选项拼好传进来。

        已在运行则不重复启动；找不到 scrcpy 抛 AdbError。返回一句状态，
        直接能读（“已启动（…）” / “已在运行” / “跳过：…”）。
        """
        if self.scrcpy_running():
            return "已在运行，未重复启动"
        if not self.scrcpy_path:
            raise AdbError("未找到 scrcpy.exe：请把 scrcpy 目录整体复制到项目 "
                           "adb/ 目录（至少包含 scrcpy.exe 及其依赖文件），"
                           "或将 scrcpy 加入系统 PATH。")
        others = self.scrcpy_sessions()
        if others:
            # 跨进程去重（S6b-6）：上一个实例没有正常退出时，它起的 scrcpy
            # 窗口还挂在桌面上，而本进程的 `_scrcpy_proc` 是空的——修前这里
            # 会再起一个，用户看到的正是“点一下连接，scrcpy 窗口加 1”。
            return ("跳过启动：设备上已有 %d 个 scrcpy 会话（桌面上多半还挂着"
                    "上一次运行留下的镜像窗口）。先关掉那些窗口，再点一次"
                    "“连接”即可重新接管。" % len(others))
        cmd = [self.scrcpy_path, "-s", self.serial] + list(extra_args)
        try:
            self._scrcpy_proc = subprocess.Popen(
                cmd, cwd=os.path.dirname(self.scrcpy_path),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as e:
            raise AdbError(f"scrcpy 启动失败：{e}")
        used = " ".join(extra_args) if extra_args else "scrcpy 默认参数"
        return "已启动（%s）" % used
