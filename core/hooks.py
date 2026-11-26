# -*- coding: utf-8 -*-
"""Session 与外壳之间的四个回调（V4 S4 的接口契约）。

S4 把状态机从 Tk 外壳里搬进 `core.session.Session`，搬完之后 Session 不许
再 import 任何 Tk 相关模块：它要看的东西（截帧、日志、成绩、状态）只能
从下面四个回调出去，由外壳决定显示到哪里——Tk 面板、命令行、测试里的
记录器，都只是不同的实现。

契约（实现方必须遵守）：

`on_log(message)`
    一行人类可读日志，已去掉时间戳与前缀。**会在工作线程被调用**，Tk 实现
    必须自己 `after()` 回主线程，不能在回调里直接改控件。

`on_stats(stats)`
    成绩变化后调用一次，`stats` 是只读快照 `{"answered": int}`（拷贝，改它
    不影响 Session）。用于刷新界面计数，不打日志。

`on_frame(frame, role)`
    每轮拿到新帧时调用，`frame` 是 RGB 的 numpy 数组（`shape == (h, w, 3)`），
    `role` 取 `FRAME_QUESTION / FRAME_RESULT / FRAME_AI / FRAME_OTHER`。用于
    实时预览与调试叠加层；**实现方不得修改 frame**（Session 之后还要拿它
    做 OCR 与存图）。

`on_state(state, prev)`
    页面状态发生变化时调用一次（含首次，此时 prev 为 None），`state` 取
    `app_state.STATE_*` 之一。UI 可据此切换按钮可用性；日志里那行
    “页面状态：…”仍由 Session 自己发 on_log，不要在这里重复打。

容错：任何回调抛异常都不会中断自动化——统一走 `emit()`，异常被吞掉并转成
一条 on_log。这点先于 Session 落地并单独测试，免得将来把“UI 崩了”变成
“答题停了”。
"""

from app_state import STATE_QUESTION, STATE_RESULT

# on_frame 的 role 取值：前两个与页面状态同名，其余两类不属于状态机
FRAME_QUESTION = STATE_QUESTION     # 答题页（题面与选项）
FRAME_RESULT = STATE_RESULT         # 判分页
FRAME_AI = "ai"                     # 外部 AI 窗口截图
FRAME_OTHER = "other"               # 其余状态（提交中 / 组结束 / 未知）
FRAME_ROLES = (FRAME_QUESTION, FRAME_RESULT, FRAME_AI, FRAME_OTHER)


class SessionHooks:
    """四个回调的空实现；外壳按需覆写其中任意几个。

    故意做成普通类而不是 Protocol：Python 3.9 没有 `typing.Protocol` 的
    结构化子类型检查优势，而继承本类还能免费拿到“没覆写的回调是空操作”。
    """

    def on_log(self, message):
        """一行日志（工作线程）。"""

    def on_stats(self, stats):
        """成绩快照 `{"answered": int}`（工作线程）。"""

    def on_frame(self, frame, role):
        """新帧 + role（工作线程）；不要修改 frame。"""

    def on_state(self, state, prev):
        """页面状态变化（工作线程）；prev 为 None 表示首次。"""


#: 不需要任何输出的场景（命令行回放、单元测试）直接用这一份
NULL_HOOKS = SessionHooks()


class LogHooks(SessionHooks):
    """把单个 log 函数适配成 hooks。

    旧外壳（`vision.py` / `ai_bridge.py` 的 mixin）只有 `self.log` 一个出口，
    搬进 core 的实现要的是 `on_log`；这一层适配让两边都不用改调用点。
    """

    def __init__(self, log):
        self._log = log

    def on_log(self, message):
        self._log(message)


def emit(hooks, name, *args):
    """调用 `hooks.<name>(*args)`，吞掉异常并返回是否调用成功。

    Session 里所有对外通知都走这里：外壳写错一个回调不该让自动化停下。
    回调抛异常时补一条 on_log 说明（递归调用 on_log 失败则彻底放弃）。
    """
    callback = getattr(hooks, name, None)
    if callback is None:
        return False
    try:
        callback(*args)
    except Exception as e:                      # noqa: BLE001 —— 故意的兜底
        if name != "on_log":
            emit(hooks, "on_log", f"回调 {name} 出错（已忽略）：{e}")
        return False
    return True
