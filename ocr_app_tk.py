# -*- coding: utf-8 -*-
"""过渡期 Tk 适配器（V4 S4.5）：旧 UI 仍可启动，S5 换 Qt 外壳后删除。

Tk 外壳（`ocr_app.OCRApp`）只管窗口、控件与「点开始那一刻」的参数快照；
跑一次自动化所需的现场在这里翻译给 core：

- `TkHooks` 把 Session 的四个回调接回 Tk：日志走 `log()`（自带线程切换），
  计数与页面状态回写外壳字段；预览仍由外壳自己的线程按固定帧率截图，
  所以 `on_frame` 不覆写（空操作）。
- `TkShell.build_session()` 用 `core.app.build_session()` 组装，标定坐标、
  AI 桥与 OCR 预热闸门都在启动时取一次，运行期不再读 Tk 控件。
- `TkShell.run()` 是工作线程入口：组 Session 失败也要落一条日志，
  `is_running` 在 finally 复位——停止按钮据此放行下一次启动。

S5 之后 Qt 外壳写一份等价的组装即可，`core/app.py` 一行不用改。
"""

from core.aibridge import AiAnswerSource
from core.app import build_session
from core.hooks import SessionHooks


class TkHooks(SessionHooks):
    """Session 的四个回调 → OCRApp（与 V3.4 的日志/计数口径一致）。"""

    def __init__(self, app):
        self.app = app

    def on_log(self, message):
        self.app.log(message)

    def on_stats(self, stats):
        self.app.stats = dict(stats)

    def on_state(self, state, prev):
        self.app._last_state = state


class TkShell:
    """把 OCRApp 的现场装成一次 `core.session.Session` 运行。"""

    def __init__(self, app):
        self.app = app

    def build_session(self):
        app = self.app
        hooks = TkHooks(app)
        return build_session(
            app.adb, app.cfg, hooks,
            answerer=AiAnswerSource(
                app._ai_bridge(), app.cfg,
                roi=app.ai_page_roi, input_pos=app.ai_input_pos,
                send_pos=app.ai_send_pos, scroll_pos=app.scroll_pos,
                hooks=hooks),
            workspace=app._workspace, lock=app.adb_lock,
            ready=app._wait_ocr_ready, stop_event=app.stop_event)

    def run(self):
        app = self.app
        try:
            session = self.build_session()
            app._session = session
            session.run()
        except Exception as e:      # 组 Session 就失败（参数/标定异常）也要说一声
            app.log(f"任务异常终止：{e}")
        finally:
            app.is_running = False  # 线程真正退出后才放行下一次启动


def build_app():
    """构造旧 Tk 外壳；延迟 import——ocr_app 反过来要用 `TkShell`。"""
    from ocr_app import OCRApp
    return OCRApp()


def run():
    """进程入口：建窗口并进入 Tk 主循环（main.py 只调这里）。"""
    app = build_app()
    app.root.mainloop()
