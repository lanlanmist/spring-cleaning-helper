"""自动化外壳：把 OCRApp 的现场装进 `core.session.Session` 再跑。

V3.4 的流程（判态、长题滚动采集、判分页补读、提交轮询、导出与截图）在
S4.4 已全部搬进 `core/session.py`；本模块只剩三件事：

1. 把 hooks / 设备 / 答题来源 / 导出器 / 截图口 / 预热闸门交给 Session；
2. 停止信号与外壳共用同一个 `Event`——UI 的“停止”与全局 Esc 直接生效；
3. 维护 `is_running`，其余收尾（导出、日志）由 Session 的 finally 负责。

截图命名仍留在这里：Session 只决定“什么时候该存”，`q` / 无前缀 / `ai`
三种前缀与目录归属是外壳的约定（与 V3.4 的截图目录一致）。
"""

import os
import time

from PIL import Image

from core.aibridge import AiAnswerSource
from core.device import Device
from core.hooks import LogHooks, SessionHooks
from core.session import SHOT_AI, SHOT_QUESTION, SHOT_RESULT, Session

SHOT_PREFIX = {SHOT_QUESTION: "q", SHOT_RESULT: "", SHOT_AI: "ai"}
SHOT_LABEL = {SHOT_QUESTION: "题目", SHOT_RESULT: "判分", SHOT_AI: "AI 页面"}


class _ShellHooks(SessionHooks):
    """把 Session 的四个回调接到 OCRApp 上（日志、计数、状态）。

    预览不在这里推：外壳自己有预览线程，按固定帧率截帧；Session 的
    on_frame 只给测试与将来的调试叠加层用，这里不覆写即为空操作。
    """

    def __init__(self, shell):
        self.shell = shell

    def on_log(self, message):
        self.shell.log(message)

    def on_stats(self, stats):
        self.shell.stats = dict(stats)

    def on_state(self, state, prev):
        self.shell._last_state = state


class AutomationMixin:
    """状态机外壳：组一次 `Session` 并运行。"""

    # ==================================================================
    # 主循环
    # ==================================================================
    def _main_loop(self):
        try:
            session = self._build_session()
            self._session = session
            session.run()
        except Exception as e:      # 组 Session 就失败（参数/标定异常）也要说一声
            self.log(f"任务异常终止：{e}")
        finally:
            # 收尾日志与导出都在 Session 的 finally 里，这里只复位状态位
            self.is_running = False

    def _build_session(self):
        hooks = _ShellHooks(self)
        return Session(
            self.adb, self.cfg, hooks,
            device=Device(self.adb, LogHooks(self.log), lock=self.adb_lock),
            answerer=self._answer_source(hooks),
            exporter=self._exporter,
            shot_saver=self._save_shot,
            ready=self._wait_ocr_ready,
            stop_event=self.stop_event,
            run_dir=self._run_dir,
            shot_dir=self._shot_dir,
        )

    def _answer_source(self, hooks):
        """答题来源：S4.3 的 `AiBridge` + 本次运行的标定与参数。"""
        return AiAnswerSource(
            self._ai_bridge(), self.cfg,
            roi=self.ai_page_roi, input_pos=self.ai_input_pos,
            send_pos=self.ai_send_pos, scroll_pos=self.scroll_pos,
            hooks=hooks)

    # ==================================================================
    # 截图落盘（Session 与 AiBridge 共用）
    # ==================================================================
    def _save_shot(self, role, frame, index):
        """存一帧到本次的截图目录；命名 q / 判分 / ai 与 V3.4 一致。"""
        shot_dir = getattr(self, "_shot_dir", None)
        if frame is None or not shot_dir:
            return
        name = f"{SHOT_PREFIX[role]}{index:03d}_{time.strftime('%H%M%S')}.png"
        path = os.path.join(shot_dir, name)
        try:
            Image.fromarray(frame).save(path)
        except (OSError, ValueError) as e:
            self.log(f"{SHOT_LABEL[role]}截图保存失败：{e}")
            return
        self.log(f"{SHOT_LABEL[role]}截图已保存：{name}")

    def _save_ai_page_shot(self, frame):
        """AI 页面读不到答案时的存图（AiBridge 的回调）。"""
        self._save_shot(SHOT_AI, frame, self.stats["answered"] + 1)
