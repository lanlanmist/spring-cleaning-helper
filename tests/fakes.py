# -*- coding: utf-8 -*-
"""Session 的测试替身：FakeAdb（假手机）与 RecordingHooks（假外壳）。

S4 起状态机住在 `core.session.Session` 里，它对手机的依赖收敛成
`adb.screencap() / tap() / swipe()` 三个调用，对界面的依赖收敛成
`core.hooks.SessionHooks` 的四个回调。于是“跑 5 题”不再需要真机与 Tk：
喂一组帧、注入录好的 OCR 行即可。

FakeAdb 的语义（刻意与 AdbService 对齐，别改成更宽松的）：
- `screencap()` 每调一次前进一帧，帧用尽后默认重复最后一帧
  （真机上“页面没变化”就是这个表现）；`repeat_last=False` 时抛 AdbError；
- `tap()/swipe()` 只记录，不改变帧——点击带来的页面切换由调用方显式
  `push()` 下一帧来表达，测试才看得清“哪一帧对应哪一次操作”；
- 坐标按 `int()` 取整，与 AdbService 一致（它把 float 截断成 int 再拼命令）。
"""

import glob
import os

import numpy as np
from PIL import Image

from adb_service import AdbError
from core.hooks import SessionHooks


class FakeAdb:
    """按顺序吐帧、记录输入的 AdbService 替身。"""

    def __init__(self, frames=(), repeat_last=True, resolution=(1080, 2310),
                 density=440):
        self.frames = [np.asarray(frame) for frame in frames]
        self.repeat_last = repeat_last
        self.resolution = tuple(resolution)
        self.density = density
        self.adb_path = "fake-adb"
        self.scrcpy_path = None
        self.serial = "fake-serial"
        self.taps = []            # [(x, y), ...]
        self.swipes = []          # [(x1, y1, x2, y2, duration_ms), ...]
        self.screencaps = 0       # 截图调用次数（含重复读同一帧）
        self.shell_steps = []     # apply_shell_steps 收到的参数表
        self.scrcpy_args = []     # launch_scrcpy 收到的参数表（S5.4 设备页用）
        self.fail_screencaps = 0  # 接下来 N 次截图抛 AdbError（模拟掉线）
        # S8 断线自愈：`offline=True` 时 list_devices 返回空、截图报 adb 的
        # “设备不在”原文；`screencap_error` 可换掉那句原文（普通失败用）
        self.offline = False
        self.screencap_error = "截图失败（FakeAdb 注入）"
        self.reconnects = 0
        self.reconnect_error = None
        # S10：`get_model()` / `foreground_package()` 的返回值（可直接改）
        self.model_name = "HONOR V20"
        self.model_serial = None
        self.foreground = "com.jnbank.jnsg"

    # ------------------------------------------------------------------
    # 构造
    # ------------------------------------------------------------------
    @classmethod
    def from_dir(cls, folder, pattern="*.png", **kwargs):
        """按文件名顺序把目录里的 png 读成帧序列。"""
        paths = sorted(glob.glob(os.path.join(folder, pattern)))
        if not paths:
            raise FileNotFoundError(f"目录里没有 png：{folder}")
        return cls([np.array(Image.open(p).convert("RGB")) for p in paths],
                   **kwargs)

    # ------------------------------------------------------------------
    # AdbService 同名接口
    # ------------------------------------------------------------------
    def list_devices(self):
        if self.offline:
            return []
        return [(self.serial, "FakePhone")]

    def reconnect(self):
        """记一次重连；`reconnect_error` 非空时抛出来（模拟 adb 也没设备可连）。"""
        self.reconnects += 1
        if self.reconnect_error is not None:
            raise AdbError(self.reconnect_error)

    def ensure_adb(self):
        """与 AdbService 对齐："adb 找不到"抛 AdbError，这里永远找得到。"""

    def get_resolution(self):
        return self.resolution

    def get_density(self):
        return self.density

    # S10：机型与前台包名——设备页预览要显示机型、超能模式要读前台 App
    def get_model(self, serial=None):
        """`serial` 只在“刷新时顺手读机型”那条路上给（还没选定设备）。"""
        self.model_serial = serial
        return self.model_name

    def foreground_package(self):
        return self.foreground

    def screencap(self):
        if self.offline:
            # 设备不在了：报 adb 的原文，让 Device.offline 能认出来（S8）
            raise AdbError("adb 返回错误：error: no devices/emulators found")
        if self.fail_screencaps > 0:
            # 注入的失败不消耗帧号：真机上掉线也不会把页面往后推一页
            self.fail_screencaps -= 1
            raise AdbError(self.screencap_error)
        self.screencaps += 1
        if not self.frames:
            raise AdbError("FakeAdb 没有可用帧")
        total = len(self.frames)
        if self.screencaps > total and not self.repeat_last:
            raise AdbError("FakeAdb 帧已用尽")
        return self.frames[min(self.screencaps - 1, total - 1)]

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))

    def swipe(self, x1, y1, x2, y2, duration_ms=400):
        self.swipes.append((int(x1), int(y1), int(x2), int(y2),
                            int(duration_ms)))

    def apply_shell_steps(self, steps):
        self.shell_steps.extend((desc, list(args)) for desc, args in steps)
        return [(desc, None) for desc, _ in steps]

    def launch_scrcpy(self, extra_args=()):
        self.scrcpy_args = list(extra_args)
        return "fake-scrcpy"

    # ------------------------------------------------------------------
    # 给测试用的辅助
    # ------------------------------------------------------------------
    def push(self, frame):
        """追加一帧（模拟点击后页面变化）。"""
        self.frames.append(np.asarray(frame))
        return self

    def reset_taps(self):
        """清空输入记录，便于按“这一题点了什么”分段断言。"""
        self.taps.clear()
        self.swipes.clear()


class FakeClock:
    """可控时钟：`now()` 给 Session 算耗时，`advance()` 当“等待”用。

    Session 的超时判据用注入的时钟，所以测试里既不会真的睡，也不会因为
    “一秒没过去”把轮询拖成死循环。
    """

    def __init__(self, start=0.0):
        self.t = float(start)
        self.slept = 0.0

    def now(self):
        return self.t

    def advance(self, seconds):
        self.t += float(seconds)
        self.slept += float(seconds)
        return False                 # 不表示“被要求停止”


class RecordingHooks(SessionHooks):
    """把四个回调原样记下来，供测试断言。"""

    def __init__(self):
        self.logs = []            # [str, ...]
        self.stats = []           # [dict, ...]
        self.frames = []          # [(role, shape), ...]
        self.states = []          # [(state, prev), ...]

    def on_log(self, message):
        self.logs.append(message)

    def on_stats(self, stats):
        self.stats.append(dict(stats))

    def on_frame(self, frame, role):
        self.frames.append((role, tuple(np.shape(frame))))

    def on_state(self, state, prev):
        self.states.append((state, prev))

    # 常用断言的小工具（不作为契约的一部分）
    def texts(self):
        return "\n".join(self.logs)


class FakeDesktop:
    """PC 侧桌面的替身：把剪贴板 / 鼠标 / 截屏换成可断言的记录。

    S4.3 起 `core.aibridge.AiBridge` 只认 `DesktopDriver` 的六个动作，
    于是“发题给了什么文本、点在哪、滚了几格”全都能在内存里核对，
    不必启动 pyautogui，也不会真的动鼠标。

    `frames` 按序吐帧（用尽后重复最后一帧），对应“AI 页面越答越长”；
    传 `frames=None` 则每次 grab 都返回 None（模拟未标定 / 截不到屏）。
    """

    def __init__(self, frames=None):
        if frames is not None and not isinstance(frames, (list, tuple)):
            frames = [frames]
        self.frames = list(frames) if frames else []
        self.copied = []          # [str, ...]
        self.clicks = []          # [(x, y), ...]
        self.hotkeys = []         # [("ctrl", "v"), ...]
        self.moves = []           # [(x, y, duration), ...]
        self.scrolls = []         # [(units, x, y), ...]
        self.grabs = []           # [roi, ...]
        self._grab_count = 0

    def copy(self, text):
        self.copied.append(text)

    def click(self, x, y):
        self.clicks.append((x, y))

    def hotkey(self, *keys):
        self.hotkeys.append(tuple(keys))

    def move_to(self, x, y, duration=0.2):
        self.moves.append((x, y, duration))

    def scroll(self, units, x, y):
        self.scrolls.append((units, x, y))

    def grab(self, roi):
        self.grabs.append(roi)
        if not self.frames:
            return None
        index = min(self._grab_count, len(self.frames) - 1)
        self._grab_count += 1
        return self.frames[index]
