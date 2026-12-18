# -*- coding: utf-8 -*-
"""状态机门面：截图 → 判态 → 答题 / 提交 / 翻页（V4 S4.1）。

和 V3.4 的 `automation.AutomationMixin`（S4.5 已删除）做的是同一件事，
区别只在依赖：

- 手机：只认注入进来的 `Device`（`.screencap() / .tap() / .swipe()`），
  不认识 adb、锁与 `AdbError`；
- 界面：只认 `hooks` 的四个回调（`core/hooks.py`），不认识 Tk；
- 答案来源：只认注入的 `answerer(question, options, miss) -> "B"` 函数，
  S4.3 再把它接到剪贴板 + pyautogui 上；
- OCR：只认注入的 `ocr(frame) -> [(box, text)]`；不注入时走真实引擎。

于是“跑 5 题”在测试里就是：`FakeAdb(10 张真机帧) + load_replay() 的 OCR
行 + 一个按题库作答的 answerer`，全程秒级、不碰手机。

S4.4 把 V3.4 留在 `AutomationMixin` 里的最后一截也搬了进来：长题滚动采集、
判分页下滚补读、提交轮询（`_wait_and_submit`）、题目导出与三类截图。
外壳（S4.5 是 `TkShell`，S5.5b 起换成 `ui/automation_model.py`）只负责
“把现场装进 Session 再 run”。

依赖在 S4.1 的四样之外又多了三样，都是可选的：

- `exporter`：有 `add(record)` / `finalize()`，`None` 表示不记录；
- `shot_saver(role, frame, index)`：什么时候该存图由这里决定，文件名、
  目录与日志归外壳（role 取 `question` / `result` / `ai`）；
- `ready()`：OCR 预热闸门，返回 False 则本轮不跑（日志由外壳打）。

S7.6 起多一样可选的 `flow`：超能模式的编排（`core/flow.py`）。它把手机从
桌面送进答题页，并在“本组结束 / 这一屏认不出”时换一张卡。Session 只认它
的三个动作与一屏 `(frame, lines)`，不认识 Spine / Dashboard：

- `run()` 开头先 `flow.open()`，拿到的那一屏直接当第一轮的现场（不重复截图）；
- `STATE_GROUP_END` 且挂了 flow：不再点「再来一组」，改成 `flow.next_quiz()`；
- `STATE_UNKNOWN` 且挂了 flow：算一次 `flow.refresh()`（有次数上限），
  换到新的一屏就继续答题，换不到就停手。

S11 起“到上限”不再等于“收工”：自动上限是**按科目**算的，到点先
`flow.next_subject()` 换下一个没刷够的科目，只有清单里全够数（编排交回
`(None, [])`）才停。预算基线跟着编排的 `token` 走——同一科目里答完一组
回列表重进，`token` 不变，基线也就不会重置（真机 2026-12-02 就是在这里
把 50 题刷成了 59 题）。

S7.8 起再多一样可选的 `cdp`：直接读 WebView 的 DOM 取题干与选项
（`core/cdp.py`）。它只替换“题目从哪来”这一小段——判态、提交、判分、点击
仍走 OCR 那套。CDP 只能更快，不能成为唯一通道：没开调试、端口打不通、
DOM 结构变了都只是“这一次没取到”，当场回退 `vision.parse_page()`。

S8 起多了**断线自愈**：截图失败不再一律算“这一轮失败”。`Device.offline`
为真（adb 明说设备不在了）时挂起等重连——状态切“设备离线”，由注入的
`Reconnector` 按 2s / 15s 的节奏问与重连，超过 `reconnect_timeout_min`
才真停；回来就重建 CDP 通道，**当前题的现场原样保留**（`answer_ctx` 不动，
已发的答案与已点的字母都不重来）。

S22 起多了**简答题**：编排的当前科目是简答时（`flow.essay_active`），这一轮
不进“截图 → OCR 判态”那套，而是交给 `core/essay.EssayRunner` 走 CDP：
等题干加载完 → 切文字模式 → 写答案 → 发送 → 等解析 → 点下一题。答案来源
是注入的 `essay_answerer(question) -> str`（内置浏览器给的一段文字）。题数
照 choice 那套算：答完一题 `stats["answered"] += 1`，到科目的自动上限就
`flow.next_subject()`。
"""

import os
import re
import threading
import time

from app_state import (STATE_GROUP_END, STATE_PAUSED_OFFLINE, STATE_QUESTION,
                       STATE_RECONNECTING, STATE_RESULT, STATE_SUBMITTED,
                       STATE_UNKNOWN)
from config import (AI_ANSWER_MAX_MISS, AUTO_CLICK_RESPONSE_MS,
                    AUTO_SCROLL_SETTLE_MS, AUTO_STEP_MS, AUTO_SUBMIT_WAIT_S,
                    DEFAULT_RECONNECT_TIMEOUT_MIN, MAX_CONSECUTIVE_FAILURES,
                    MAX_LONG_Q_SCROLLS, SAME_ROW_X, SAME_ROW_Y, SCROLL_SETTLE_S,
                    WORD_FINISH, WORD_LOADING)
from core import cdp as cdp_channel
from core import codeblock
from core import essay as essay_mod
from core import state as page_state
from core.device import Device
from core.exporter import split_question
from core.hooks import (FRAME_OTHER, FRAME_QUESTION, FRAME_RESULT,
                        NULL_HOOKS, emit)
from core.reconnect import Reconnector
from core.vision import (Vision, normalize_answer, question_key,
                         result_fingerprint)
from layout_profile import DEFAULT_LAYOUT
from quiz_parser import OPTION_NOISE, edge_cut_lines

IDLE_S = 0.5            # 两轮之间的间隔（与 V3.4 的 _main_loop 一致）
SUBMIT_POLL_S = 0.5     # 提交轮询间隔（与 V3.4 的 _wait_and_submit 一致）
GROUP_END_BTN = "再来一组"
SUBMIT_BTN = "确定"
SHOT_QUESTION = "question"
SHOT_RESULT = "result"
SHOT_AI = "ai"
# 发给 AI 的题干里，被屏幕右缘切断的代码行后补一句，告诉模型“这是缺信息”，
# 而不是“代码本身就写成这样”（真机 q005 因此被答成“无输出”）
EDGE_CUT_TIP = " …（屏幕右缘截断）"
EDGE_CUT_NOTE = ("（说明：本题代码块在手机上不换行，右侧超出屏幕的部分"
                 "已被裁掉，上面有代码行可能不完整。）")

# 页面状态 → on_frame 的 role（未知状态归 other）
ROLE_OF_STATE = {
    STATE_QUESTION: FRAME_QUESTION,
    STATE_RESULT: FRAME_RESULT,
    STATE_SUBMITTED: FRAME_OTHER,
    STATE_GROUP_END: FRAME_OTHER,
    STATE_UNKNOWN: FRAME_OTHER,
}


def _no_answerer(question, options, miss=0):
    """未注入答案来源时的占位：说明原因并当作“读不到答案”。"""
    return None


def _clean_answer(text):
    """AI 回的原样字母串 → 去噪、去重保序（“A,C” 与 “AC” 等价）。"""
    letters = re.sub(r"[^A-H]", "", (text or "").upper())
    return "".join(dict.fromkeys(letters))


def _same_row(pos1, pos2):
    """两个点击坐标是否落在同一行（判据见 config.SAME_ROW_*）。"""
    return (abs(pos1[0] - pos2[0]) <= SAME_ROW_X
            and abs(pos1[1] - pos2[1]) <= SAME_ROW_Y)


def _has_finish_button(ocr_lines, frame_h):
    """本组最后一题：顶部区域出现“完成”而不是“下一题”。"""
    top = frame_h * DEFAULT_LAYOUT.button_top_ratio
    return any(t.strip() == WORD_FINISH
               and page_state.box_center(box)[1] <= top
               for box, t in ocr_lines)


def _dom_question(data):
    """CDP `quiz()` 的返回 → `(题干, {字母: {"pos", "text"}})`；不合格给空值。

    选项坐标用 DOM 里的 `px`（设备像素，与 `adb shell input tap` 同一坐标系），
    所以点击不用换算；`text` 已经被 `core.cdp.normalize_quiz()` 擦掉重复字母。
    字母只认 A~H（与 `MAX_OPTION_LETTERS` 同口径），其余形状一律跳过——
    宁可少一个选项让调用方回退 OCR，也不要把脏坐标点下去。
    """
    if not isinstance(data, dict) or not data.get("ok"):
        return "", {}
    stem = str(data.get("stem") or "").strip()
    options = {}
    for item in data.get("options") or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip().upper()
        px = item.get("px")
        if len(label) != 1 or label not in "ABCDEFGH":
            continue
        if not isinstance(px, (list, tuple)) or len(px) < 2:
            continue
        try:
            pos = (float(px[0]), float(px[1]))
        except (TypeError, ValueError):
            continue
        options[label] = {"pos": pos,
                          "text": str(item.get("text") or "").strip()}
    return stem, options


class Session:
    """一次自动化运行的完整现场：状态机 + 统计 + 跨轮记忆。"""

    def __init__(self, adb, config, hooks=None, *, ocr=None, answerer=None,
                 device=None, clock=None, waiter=None, stop_event=None,
                 exporter=None, shot_saver=None, ready=None,
                 run_dir=None, shot_dir=None, clipboard=None,
                 clipboard_write=None, flow=None, cdp=None,
                 reconnector=None, essay_answerer=None):
        self.cfg = config
        self.hooks = hooks if hooks is not None else NULL_HOOKS
        self.vision = Vision(hooks=self.hooks, ocr=ocr)
        self.answerer = answerer if answerer is not None else _no_answerer
        self.adb = adb
        self.device = device if device is not None else Device(adb, self.hooks)
        self._clock = clock if clock is not None else time.monotonic
        self._waiter = waiter          # 测试注入；产品里用 stop_event.wait

        # 停止信号由外壳传入时两边共用一个 Event：UI 的“停止”直接生效
        self.stop_event = (stop_event if stop_event is not None
                           else threading.Event())
        self.is_running = False
        self.stats = {"answered": 0}
        self.state = None

        # --- 落盘与闸门（S4.4） ---
        self.exporter = exporter        # add() / finalize()；None = 不记录
        self._shot_saver = shot_saver   # (role, frame, index) -> None
        self._ready = ready             # () -> bool，OCR 预热闸门
        self.run_dir = run_dir          # 本次任务目录（0 题时清理空目录用）
        self.shot_dir = shot_dir
        # 读/写电脑剪贴板（默认 pyperclip）：题目的代码块靠它取回被屏幕右缘
        # 裁掉的原文，见 `_grab_code_blocks`
        self._clipboard = (clipboard if clipboard is not None
                           else codeblock.read_clipboard)
        self._clipboard_write = (clipboard_write if clipboard_write is not None
                                 else codeblock.write_clipboard)
        # 超能模式编排；None = 经典流程（从当前屏幕开始答题）。
        # `_pending` 是编排刚交回来的那一屏：第一轮直接用，省一次截图与 OCR。
        self.flow = flow
        self._pending = None
        # CDP 取题（S7.8）：None = 只走 OCR；外壳按 `supermode.data_source`
        # 决定注不注入。它只替换“题干与选项从哪来”，判态与判分仍走 OCR。
        self.cdp = cdp
        # 简答题（S22）：文本答案来源与 CDP 问答驱动。两者都在时，编排一旦
        # 把当前科目切到简答，这一轮就不走 OCR 状态机
        self.essay_answerer = essay_answerer
        self._essay = None
        self._essay_miss = 0
        # 断线自愈（S8）：注入的优先（测试用）；None 则第一次掉线时按
        # `cfg.reconnect_timeout_min` 现造一个，造好就一直复用
        self._given_reconnector = reconnector
        self._built_reconnector = None

        # --- 跨轮现场（V3.4 散在 OCRApp 上的那几项） ---
        self.answer_ctx = None      # {"key", "answer", "clicked", "tapped", "miss"}
        self.last_answer = None     # 上一题我方作答，用于与正确答案对比
        self.last_tapped = {}       # 真正点下去的字母 → 坐标
        self.pending_record = None  # 答题页暂存，等判分页补上正确答案
        self.last_result_fp = None  # 上一张判分页指纹
        self.scroll_index = {}      # 长题：字母 → 相对页面顶部的下滚屏数
        self.scrolled_down = 0      # 长题：当前已下滚的屏数
        # 上限（S10）：`_limit_mark` 记“哪个上限在哪个卡标记下生效”，换卡才
        # 重设基线；`_limit_base` 是那一轮开始时已答的题数
        self._limit_mark = None
        self._limit_base = 0

    # ==================================================================
    # 对外
    # ==================================================================
    def stop(self):
        """请求停止：当前等待立即返回，循环在下一轮退出。"""
        if not self.stop_event.is_set():
            self.stop_event.set()
            self._log("收到停止请求，正在收尾。")

    def run(self, max_rounds=None):
        """主循环，返回本次完成的题数。`max_rounds` 仅供测试与调试限轮。"""
        failures = 0
        rounds = 0
        self.is_running = True
        try:
            # 预热未完成时先等（UI 不冻结，Esc 仍可停止）
            if self._ready is not None and not self._ready():
                return self.stats["answered"]
            if self.flow is not None and not self._enter_supermode():
                return self.stats["answered"]
            while not self.stop_event.is_set():
                rounds += 1
                if self.run_once():
                    failures = 0
                else:
                    failures += 1
                    if failures >= MAX_CONSECUTIVE_FAILURES:
                        self._log(f"连续 {failures} 轮失败，自动停止。")
                        break
                if self._limit_reached():
                    # S11：本科目够数只换科目，不结束整轮
                    if not self._supermode_next_subject():
                        break
                if max_rounds and rounds >= max_rounds:
                    break
                if self._wait(IDLE_S):
                    break
        except Exception as e:                 # 兜底：不让线程静默挂死
            self._log(f"任务异常终止：{e}")
        finally:
            self.is_running = False
            self._close_cdp()
            self._finish_export()
            self._log(f">>> 自动化已安全停止，本次共完成 "
                      f"{self.stats['answered']} 题。")
        return self.stats["answered"]

    def run_once(self):
        """执行一轮：简答题交给 CDP 问答，其余截图 + OCR 判态并处理。

        返回 True 表示本轮成功。
        """
        if self._essay_active():
            return self._essay_round()
        pending, self._pending = self._pending, None
        if pending is not None:
            # 编排刚交回来的一屏（S7.6）：不再重复截图与 OCR
            frame, lines = pending
        else:
            frame = self.device.screencap()
            if frame is None:
                return self._handle_device_lost()
            lines = self._ocr(frame)
        if not lines:
            self._log("OCR 识别失败或无内容。")
            return False

        state, target = page_state.detect_state(lines, frame.shape[0])
        self._enter_state(state, target, len(lines))
        emit(self.hooks, "on_frame", frame,
             ROLE_OF_STATE.get(state, FRAME_OTHER))

        if state == STATE_GROUP_END:
            if self.flow is not None:
                # 组结束正好卡在上限上：直接换科目，省一次“多答一组”
                if self._limit_reached():
                    return self._supermode_next_subject()
                return self._supermode_turn("本组已结束")
            self._log(f"检测到组结束页面，点击“{GROUP_END_BTN}”。")
            self.pending_record = None
            self.answer_ctx = None
            return self._tap(target, GROUP_END_BTN)

        if state == STATE_RESULT:
            return self._handle_result(frame, lines, target)

        if state == STATE_SUBMITTED:
            self._log(f"检测到“{SUBMIT_BTN}”按钮，点击提交。")
            return self._tap(target, SUBMIT_BTN)

        if state == STATE_QUESTION:
            return self._handle_question(frame, lines)

        if self.flow is not None:
            # 认不出这一屏多半是“断题/被弹窗挡住”，交给编排重进一次
            return self._supermode_turn("这一屏认不出（可能断题）", refresh=True)
        self._log("当前页面无法识别，请确认手机处于答题 APP。")
        return False

    # ==================================================================
    # 断线自愈（S8，功能 6b）：设备掉线就挂起，回来从当前题接着答
    # ==================================================================
    def _handle_device_lost(self):
        """截图没拿到时问一句“是不是设备不在了”，按需挂起等重连。

        返回 True = 等到了、设备已回来：这一轮不算失败，下一轮重新截一屏，
        `answer_ctx` 原样保留，所以还在当前题上，已发的答案不重发。

        返回 False = 确实拿不到屏：普通失败（锁超时、解码失败）照旧，
        等超时或用户按停止也都交给 `run()` 的 `finally` 收尾。
        """
        if not getattr(self.device, "offline", False):
            return False
        reconnector = self._reconnector()
        if reconnector is None:
            return False                      # 没有 adb 句柄：退化成普通失败
        self._set_state(STATE_PAUSED_OFFLINE)
        self._log("截图拿不到：设备离线，暂停答题，等它回来（最多 %.0f 分钟）。"
                  % (self._wait_minutes(reconnector)))
        if not reconnector.wait_online():
            if self.stop_event.is_set():
                return False                  # 用户自己按的停止，收尾交给 run()
            self._log("设备没能回来，本次任务停止；已记录的题目与截图都留在"
                      "本次任务目录里。")
            self.stop_event.set()
            return False
        self._rebuild_channel()
        self._log("设备已回来，重新截一屏继续当前题"
                  "（本题已发的答案与已点的字母都保留）。")
        return True

    def _reconnector(self):
        """注入的优先；否则第一次真掉线时现造一个，之后一直复用。"""
        if self._given_reconnector is not None:
            # 注入的重连器（测试用）：把“试了第 n 次”的进度回调接上，
            # 界面才显示得出“正在重连 (n)”
            given = self._given_reconnector
            if getattr(given, "on_attempt", None) is None and \
                    hasattr(given, "on_attempt"):
                given.on_attempt = self._note_reconnect
            return given
        if self.adb is None:
            return None
        if self._built_reconnector is None:
            self._built_reconnector = Reconnector(
                self.adb, self.hooks, clock=self._clock,
                sleep=self._waiter, stop_event=self.stop_event,
                timeout_s=self._wait_minutes() * 60.0,
                on_attempt=self._note_reconnect)
        return self._built_reconnector

    def _wait_minutes(self, reconnector=None):
        """最多等几分钟（日志文案与重连超时同源：界面上设的就是这个数）。"""
        if reconnector is not None:
            return float(getattr(reconnector, "timeout_s", 0.0)) / 60.0
        minutes = getattr(self.cfg, "reconnect_timeout_min", 0) or 0
        if minutes <= 0:
            minutes = DEFAULT_RECONNECT_TIMEOUT_MIN
        return float(minutes)

    def _note_reconnect(self, count):
        """重连每试一次报一次：状态切“正在重连”，计数供界面显示 (n)。"""
        self.stats["reconnect"] = count
        self._emit_stats()
        self._set_state(STATE_RECONNECTING)

    def _rebuild_channel(self):
        """设备回来后：走 CDP 的先撤旧 forward 与连接再重开（失败只记日志）。"""
        if self.cdp is None:
            return
        self._close_cdp()
        reopen = getattr(self.cdp, "open", None)
        if reopen is None:
            return
        try:
            reopen()
        except Exception as e:               # noqa: BLE001 —— 连不上就退回 OCR
            self._log(f"设备回来后 CDP 重连失败（{e}），这一程改用 OCR 解析。")

    def _set_state(self, state):
        """只发状态、不打“页面状态：…”那行（离线/重连不是 OCR 判出来的）。"""
        if state == self.state:
            return False
        prev, self.state = self.state, state
        emit(self.hooks, "on_state", state, prev)
        return True

    # ==================================================================
    # 超能模式（S7.6）：编排交回来的那一屏 + 换卡/重进
    # ==================================================================
    def _enter_supermode(self):
        """`run()` 开头走一遍编排；成功则把那一屏排给第一轮。"""
        self._prepare_essay()
        frame, lines = self.flow.open()
        if frame is None and getattr(self.device, "offline", False):
            # 掉线（S8）：不是“进不去”，等设备回来再进一次
            if self._handle_device_lost():
                frame, lines = self.flow.open()
        if frame is None:
            self._log("超能模式：没能进入答题页，本次运行结束。")
            return False
        self._pending = (frame, lines)
        return True

    def _supermode_turn(self, reason, refresh=False, subject=False, skip=False):
        """换一屏答题页：组结束继续本科目、够数换科目、卡题重进换题、认不出重进。

        拿到新的一屏就排给下一轮，并清空答题现场——新卡的第一题与上一张卡
        的最后一题没有关系，复用 `answer_ctx` 会让它按旧题去点选项。
        """
        self._log("超能模式：" + reason + "。")
        if refresh:
            frame, lines = self.flow.refresh()
        elif skip:
            frame, lines = self.flow.skip_subject()
        elif subject:
            frame, lines = self.flow.next_subject()
        else:
            frame, lines = self.flow.next_quiz()
        if frame is None:
            if getattr(self.device, "offline", False):
                # 掉线（S8）：不是“没卡了”，等设备回来再由下一轮换卡
                return self._handle_device_lost()
            self._log("超能模式：没有可继续的任务卡，本次运行结束。")
            self.stop_event.set()
            return False
        self._pending = (frame, lines)
        self.answer_ctx = None
        self.pending_record = None
        self.state = None       # 新的一页：让下一轮把“页面状态”重新打一遍
        return True

    def _supermode_next_subject(self):
        """本科目够数了（S11）：回任务列表换下一个没刷够的科目。

        没挂编排时返回 False——手动上限/经典流程照老样子停。超能模式下手动
        上限又被人为打开时也一样：那是用户定的总量（S10“手动值优先”），
        到点该收工，不该借“换科目”再刷下去。
        """
        if self.flow is None:
            return False
        if getattr(self.cfg, "question_limit_enabled", True):
            self._log("超能模式：已到手动上限，本次运行结束。")
            self.stop_event.set()
            return False
        return self._supermode_turn("本科目够数，换下一个科目", subject=True)

    def _supermode_skip_subject(self):
        """同一题试够次数仍取不到答案（S12）：退出去，再进来重抽一屏题。

        原先到点就 `stop_event`，一道读不懂的题能把整轮拖停（用户 2026-12-02：
        “因为题目本身的问题，AI 没能给出正确答案”）。现在只要在超能模式的
        自动上限下，就交给 `flow.skip_subject()`：退回答题列表、**重进同一个
        科目**——真机取证表明退出再进 App 会重新随机出题，这道读不懂的题通常
        不会再出现（同一科连跳 `MAX_SKIPS` 次才放弃它、改刷别的科目；没得刷
        时 `flow` 交回空屏，这里照常收工）。

        经典流程与手动上限（S10“手动值优先”）没有“换科目/重进”这回事——那是
        用户定的总量，照旧停机。
        """
        if self.flow is None or getattr(self.cfg, "question_limit_enabled", True):
            self._log(f"同一题连续 {AI_ANSWER_MAX_MISS} 次未读到答案，已自动停止；"
                      "请检查 AI 页面能否正常给出答案。")
            self.stop_event.set()
            return False
        return self._supermode_turn("本题取不到答案，退出去重进一次换题",
                                    skip=True)

    # ==================================================================
    # 简答题（S22）：CDP 问答，不经 OCR 状态机
    # ==================================================================
    def _prepare_essay(self):
        """起跑前告诉编排：这次简答题能不能刷（要 CDP + 文本答案来源）。"""
        if self.flow is None or not hasattr(self.flow, "essay_ready"):
            return
        ready = self.cdp is not None and self.essay_answerer is not None
        self.flow.essay_ready = ready
        if ready or not (getattr(self.flow, "essay_rules", None) or []):
            return
        missing = "CDP 取题通道" if self.cdp is None else "内置浏览器答案来源"
        self._log(f"简答题需要「{missing}」，这次没接上，简答题科目本轮不刷。")

    def _essay_active(self):
        """当前科目是不是简答题（编排在 `_begin` 里按卡的类型置位）。"""
        return bool(self.flow is not None
                    and getattr(self.flow, "essay_active", False))

    def _essay_round(self):
        """答一道简答题：等题 → 切文字 → 写答案 → 发送 → 等解析 → 下一题。"""
        if self.cdp is None or self.essay_answerer is None:
            self._log("简答题缺少 CDP 或答案来源，本轮不答。")
            return False
        self._pending = None          # 这一屏由 CDP 读，不再交给 OCR
        self._set_state(STATE_QUESTION)
        if getattr(self.cfg, "save_questions", False):
            self._shot(SHOT_QUESTION, self.device.screencap())
        got = self._essay_runner().run_one()
        if got is None:
            self._essay_miss += 1
            if self._essay_miss >= AI_ANSWER_MAX_MISS:
                self._essay_miss = 0
                return self._supermode_skip_subject()
            return False
        self._essay_miss = 0
        question, answer = got
        self.stats["answered"] += 1
        self._emit_stats()
        self._record_essay(question, answer)
        if getattr(self.cfg, "save_shots", False):
            self._shot(SHOT_RESULT, self.device.screencap())
        self._log("简答题已作答（本次共 %d 题）：%s"
                  % (self.stats["answered"], answer[:40]))
        return True

    def _essay_runner(self):
        """简答驱动建一次就复用：`_answered` 要在题与题之间记着。"""
        if self._essay is None:
            self._essay = essay_mod.EssayRunner(
                self.cdp, self.essay_answerer,
                log=self._log, sleep=self._wait,
                # 时钟与 Session 共用一个：产品里都是 time.monotonic，测试里
                # 是假时钟——不然“等题干超时”那条路会真等满 60s
                clock=self._clock,
                should_stop=self.stop_event.is_set)
        return self._essay

    def _record_essay(self, question, answer):
        """简答题记录：题型写“简答题”，答案放进 `answer`（页面不给官方答案）。"""
        if self.exporter is None:
            return
        record = {
            "index": self.stats["answered"],
            "time": time.strftime("%H:%M:%S"),
            "qtype": "简答题",
            "question": question,
            "options": {},
            "correct": "",
            "answer": answer,
        }
        try:
            self.exporter.add(record)
        except Exception as e:      # 导出失败绝不影响答题
            self._log(f"简答题记录写入失败：{e}")

    # ==================================================================
    # 各状态分支
    # ==================================================================
    def _handle_result(self, frame, lines, target):
        """判分页：读答案、记账、与作答对比，然后点“下一题 / 完成”。"""
        correct = self.vision.correct_answer(frame, lines)
        fingerprint = result_fingerprint(lines, correct)
        repeated = (fingerprint is not None
                    and fingerprint == self.last_result_fp)
        if fingerprint is not None:
            self.last_result_fp = fingerprint

        if repeated:
            self._log("判分页与上一轮相同，判定为未翻页，重新点击按钮。")
        else:
            self.stats["answered"] += 1
            self._emit_stats()
            if not correct:
                # 答案被切在屏幕下沿外（真机 006/008）：补一次下滚
                frame, lines, correct = self._reveal_correct_answer(
                    frame, lines, correct)
            if correct:
                self._log(f"本题正确答案：{correct}")
                self._compare_answer(correct)
            self._record_result(correct)
            if getattr(self.cfg, "save_shots", False):
                self._save_result_shot(frame, lines)
            self.answer_ctx = None

        btn = "完成" if _has_finish_button(lines, frame.shape[0]) else "下一题"
        return self._tap(target, btn)

    def _handle_question(self, frame, lines):
        """答题页：取题（CDP 优先，失败回退 OCR）→ 取答案 → 点击 → 等提交。"""
        started = self._clock()
        frame_h, frame_w = frame.shape[:2]
        dom = self._dom_quiz()
        if dom is not None:
            # DOM 里选项是完整的、题干是原文：既没有“选项被挤出屏幕”，
            # 也没有“代码行被右缘切断”，所以不做滚动采集、不加切断标注
            question_text, option_pos = dom
            long_mode = False
        else:
            question_text, option_pos = self._parse_page(frame, lines)
            if not question_text and not option_pos:
                self._log("未能解析出题干或选项，本轮跳过。")
                return False

            # 长题模式：选项不足 2 个，或字母不从 A 起连续（缺项说明有选项
            # 被挤出屏幕）→ 滚动采集
            long_mode = (len(option_pos) < 2
                         or not self.vision.letters_continuous(option_pos))
            if long_mode:
                self._log(f"仅检出 {len(option_pos)} 个选项（"
                          f"{','.join(sorted(option_pos)) or '无'}），疑似题干过长，"
                          "尝试滚动采集选项…")
                question_text, option_pos = self._collect_scrolled(
                    question_text, option_pos, frame_w, frame_h, lines)
                if not question_text or not option_pos:
                    self._log("滚动后仍无法采集到题目与选项，本轮跳过。")
                    return False

        self._log(f"识别题目：{question_text[:60]}...")
        for letter, info in sorted(option_pos.items()):
            self._log(f"  选项 {letter}: {info['text'] or '（未识别到文本）'}")
        self._log("选项坐标：" + str(
            {k: (int(v["pos"][0]), int(v["pos"][1]))
             for k, v in sorted(option_pos.items())}))
        self._note_option_texts(option_pos)
        self._note_option_rows(option_pos)

        ctx = self.answer_ctx
        key = question_key(question_text, option_pos)
        if ctx is None or ctx["key"] != key:
            ctx = {"key": key, "answer": None, "clicked": set(),
                   "tapped": {}, "miss": 0}
            self.answer_ctx = ctx
            # 与 ctx 共享同一个 dict：判分页那时 ctx 已清空，还要靠它说
            # “屏幕上真选中了哪几个”
            self.last_tapped = ctx["tapped"]
            # 新题第一次看清时存一张：后面的滚动与判分页都看不到这张画面
            if getattr(self.cfg, "save_questions", False):
                self._shot(SHOT_QUESTION, frame)

        answer = ctx["answer"]
        if answer:
            self._log(f"同一题再次进入，复用上次答案：{answer}，"
                      f"已点击：{','.join(sorted(ctx['clicked'])) or '无'}")
        else:
            if self.answerer is _no_answerer:
                self._log("尚未接入答案来源，无法作答。")
                return False
            # 代码块：题目 App 的代码块不换行，超出屏幕右缘的部分 OCR 看不到，
            # 先靠右上角的「复制」按钮把完整原文取回来（长题已滚动过就不取，
            # 那时按钮坐标已失效）
            if dom is not None:
                # DOM 里的题干就是完整原文，没有“右缘被切”“代码块被裁”这回事
                ai_text = question_text
            else:
                blocks = ([] if long_mode
                          else self._grab_code_blocks(lines, frame_w))
                # 发给 AI 的题干额外标注“哪几行代码被屏幕右缘切断”；
                # question_text 本身保持干净，导出与去重都用原文本
                ai_text = self._mark_edge_cuts(question_text, lines,
                                               frame_w, frame_h)
                # 拿到完整原文时，把“被截断”的标注换掉：那句话会让模型以为还缺东西
                ai_text = codeblock.compose(ai_text, blocks,
                                            (EDGE_CUT_TIP, EDGE_CUT_NOTE))
            answer = _clean_answer(self.answerer(ai_text, option_pos,
                                                 ctx["miss"]))
            if not answer:
                if self._note_answer_miss(ctx):
                    # 试够次数仍没有答案：别为一道题整轮停机（S12）
                    return self._supermode_skip_subject()
                return False
            self._log(f"解析后答案：{answer}")
            ctx["answer"] = answer
        self.last_answer = answer

        # 逐个点击选项
        if long_mode:
            if not self._click_answers_scrolled(answer, frame_w, frame_h,
                                                ctx["clicked"], ctx["tapped"]):
                return False
        else:
            for ch in answer:
                if self.stop_event.is_set():
                    return False
                if ch in ctx["clicked"]:
                    self._log(f"选项 {ch} 已点击过，跳过重复点击。")
                    continue
                if ch not in option_pos:
                    self._log(f"答案字母 {ch} 未找到对应选项，跳过。")
                    continue
                pos = option_pos[ch]["pos"]
                if self._same_row_tapped(ch, pos, ctx["tapped"]):
                    continue
                if not self.device.tap(pos, f"选项 {ch}"):
                    return False
                ctx["clicked"].add(ch)
                ctx["tapped"][ch] = pos
                if self._wait(self._delay_s(self.cfg.step_ms, AUTO_STEP_MS)):
                    return False

        # 提交：等页面出现“确定”后点击。判分页只读得到正确答案，
        # 题干/选项要在这里先存下来，等判分页到了再补全落盘
        self.pending_record = {
            "time": time.strftime("%H:%M:%S"),
            "question": question_text,
            "options": {letter: info["text"]
                        for letter, info in option_pos.items()},
        }
        ok = self._wait_and_submit(self._submit_wait_s())
        if ok:
            # 本题已进入判分页：清空缓存，避免“再来一组”重做同一道题时
            # 因复用已点击集合而什么都不点就直接提交
            self.answer_ctx = None
        self._log(f"本题处理完毕，耗时 {self._clock() - started:.1f}s")
        return ok

    # ==================================================================
    # 落盘与截图（S4.4）
    # ==================================================================
    def _record_result(self, correct):
        """把答题页存的题目与判分页读到的正确答案合成一行写入导出器。

        导出不是答题的关键路径：写入异常只记日志，不影响流程。
        """
        pending = self.pending_record or {}
        self.pending_record = None
        if self.exporter is None:
            return
        qtype, question = split_question(pending.get("question", ""))
        record = {
            "index": self.stats["answered"],
            "time": pending.get("time") or time.strftime("%H:%M:%S"),
            "qtype": qtype,
            "question": question,
            "options": pending.get("options") or {},
            "correct": correct or "",
        }
        try:
            self.exporter.add(record)
        except Exception as e:      # 导出失败绝不影响答题
            self._log(f"题目记录写入失败：{e}")

    def _finish_export(self):
        """任务结束：补写 xlsx；整批 0 题时只清理本次创建的空目录。"""
        exporter, self.exporter = self.exporter, None
        run_dir = self.run_dir
        if exporter is not None:
            try:
                count = exporter.finalize()
            except Exception as e:
                count = 0
                self._log(f"题目与答案收尾失败：{e}")
            if count:
                self._log(f"题目与答案已保存：{count} 题 → {run_dir}/")
        if self.stats["answered"] or not run_dir:
            return
        # 整批 0 题：先删可能建出来的空「截图/」子目录再删任务目录。
        # rmdir 只在空目录上成功，历史目录与有内容的目录一律不动
        for path in (self.shot_dir, run_dir):
            if not path or not os.path.isdir(path):
                continue
            try:
                os.rmdir(path)
                self._log(f"本次未记录到题目，已清理空目录：{path}")
            except OSError:
                self._log(f"本次未记录到题目，但目录非空，已保留：{path}")

    def _shot(self, role, frame):
        """把一帧交给外壳存盘；题型决定序号（判分页已计数，题图与 AI 图提前一位）。"""
        if self._shot_saver is None or frame is None:
            return
        index = (self.stats["answered"] if role == SHOT_RESULT
                 else self.stats["answered"] + 1)
        try:
            self._shot_saver(role, frame, index)
        except Exception as e:      # 存图失败也不该打断答题
            self._log(f"截图保存失败：{e}")

    def _save_result_shot(self, frame, lines):
        """判分页截图：等“加载中”字样消失再存，免得遮罩留在图里。"""
        for _ in range(10):
            if frame is None or not any(WORD_LOADING in t
                                        for _, t in (lines or [])):
                break
            if self._wait(0.5):
                return
            frame, lines = self._snapshot()
            lines = lines or []
        if frame is None:
            self._log("判分截图失败：截图不可用。")
            return
        self._shot(SHOT_RESULT, frame)

    # ==================================================================
    # 排查提示（纯日志，不影响流程）
    # ==================================================================
    def _note_option_texts(self, option_pos):
        """选项文本有重复时提醒一句：这题只能靠 AI 猜。"""
        texts = [(letter, info["text"])
                 for letter, info in sorted(option_pos.items())
                 if info["text"]]
        if len(texts) < 2:
            return
        # 比较前削掉行首尾的噪声符号：q015 四个选项里有一个是 “‘txt”，
        # 去噪后的 “txt” 才是真实文本，不能因多一个引号就当成不同选项
        bare = [(letter, t.strip(OPTION_NOISE) or t) for letter, t in texts]
        groups = {}
        for letter, t in bare:
            groups.setdefault(t, []).append(letter)
        if len(groups) == 1:
            self._log(f"选项文本全部相同（{texts[0][1]}，疑似题面残缺），"
                      "本题只能靠 AI 推断，可能会答错。")
            return
        # 真机 11-26 q008：A 与 B 渲染后都是 “length是2”，只有这一对重复，
        # 旧口径（“全部相同”）不响，AI 漏选的那个正好落在重复的一对上
        dup = {t: ls for t, ls in groups.items() if len(ls) >= 2}
        if not dup:
            return
        parts = [f"{'/'.join(ls)} 都是“{t}”" for t, ls in dup.items()]
        self._log("选项文本重复（" + "；".join(parts)
                  + "，疑似题面残缺），本题只能靠 AI 推断，可能会答错。")

    # ------------------------------------------------------------------
    # 题干里的代码块（S6b-4）
    # ------------------------------------------------------------------
    def _grab_code_blocks(self, lines, frame_w):
        """题干含代码块时，点代码块右上角的「复制」把完整原文取回来。

        题库 App 的代码块不换行，超出屏幕右缘的部分 OCR 看不到。真机
        2026-11-27 的 SQL 题：屏幕上是 `SELECT * FROM employees WHERE
        salary`，而完整语句还有 `> 10000;`，豆包因此答“题目不完整”。
        点「复制」后手机剪贴板就有了原文，scrcpy 会同步到电脑，这里读回来
        （实测 0.11s 到达）；读不到就保持 OCR 原文，本题照旧发出去。

        只在页面没滚动过时调用：长题滚动后按钮坐标已失效，点下去可能点到
        别处（甚至选项），宁可不要这段代码。
        """
        buttons = codeblock.find_copy_buttons(lines, frame_w)
        if not buttons or self._clipboard is None:
            return []
        blocks = []
        for pos, label in buttons:
            if self.stop_event.is_set():
                break
            # 先把剪贴板写成记号：设备那边复制的内容可能跟上次一模一样，
            # scrcpy 去重后推过来的还是旧文字，不置记号就分不出“没反应”。
            marked = self._mark_clipboard()
            before = "" if marked else self._read_clipboard()
            if not self.device.tap(pos, f"代码块“{label}”按钮"):
                continue
            text = self._wait_clipboard(before,
                                        skip=codeblock.SENTINEL if marked else "")
            if text:
                blocks.append(text)
            else:
                self._log(f"点了代码块的“{label}”按钮，电脑剪贴板却没有变化"
                          "（scrcpy 没在跑？），这段代码只能按 OCR 原文发。")
        if blocks:
            self._log(f"已取回 {len(blocks)} 段代码块原文，发题时附在题干后面。")
        return blocks

    def _mark_clipboard(self):
        """把电脑剪贴板写成哨兵；成功返回 True（失败就退回比对旧内容）。"""
        try:
            return bool(self._clipboard_write(codeblock.SENTINEL))
        except Exception as e:
            self._log(f"写入剪贴板失败：{e}")
            return False

    def _read_clipboard(self):
        """读一次电脑剪贴板；读失败只记日志，不影响答题。"""
        try:
            return (self._clipboard() or "").strip()
        except Exception as e:
            self._log(f"读取剪贴板失败：{e}")
            return ""

    def _wait_clipboard(self, before, skip=""):
        """等剪贴板变成新内容；超时返回空串。

        `skip` 是非空哨兵：读到它就继续等（说明设备那边还没推过来）。
        """
        for _ in range(codeblock.CLIPBOARD_TRIES):
            if self._wait(codeblock.CLIPBOARD_POLL_S):
                return ""
            current = self._read_clipboard()
            if current and current != before and current != skip:
                return current
        return ""

    def _mark_edge_cuts(self, question_text, lines, frame_w, frame_h):
        """给被屏幕右缘切断的代码行补一句说明，只改发给 AI 的那份文本。

        真机 11-26 q005：`static void clear() { System.out.` 右半截在屏幕
        外面，AI 看到“没有输出语句”就答“无输出”，而标答是 Cleared。行内
        标注让模型知道这是缺信息；导出的题干仍用原文本，不污染题库记录。
        """
        hints = edge_cut_lines(lines, frame_w, frame_h)
        if not hints:
            return question_text
        marked, hit = question_text, 0
        for frag in hints:
            if frag in marked:
                marked = marked.replace(frag, frag + EDGE_CUT_TIP, 1)
                hit += 1
        if hit:
            self._log(f"题干有 {hit} 行代码贴屏幕右缘被切断，已在发题文本里标注。")
            return marked
        # 长题滚动后题干是多屏拼接的，子串可能对不上——退回末尾整体说明
        self._log("题干含被屏幕右缘切断的代码行，已在发题文本末尾加说明。")
        return f"{question_text}\n{EDGE_CUT_NOTE}"

    def _note_option_rows(self, option_pos):
        """两个选项的点击坐标几乎重合时喊一声：同一行点两下会被反选。"""
        items = sorted(option_pos.items())
        for i, (a, ia) in enumerate(items):
            for b, ib in items[i + 1:]:
                if _same_row(ia["pos"], ib["pos"]):
                    self._log(f"选项 {a} 与 {b} 的点击坐标几乎重合"
                              f"（{int(ia['pos'][0])},{int(ia['pos'][1])}），"
                              "疑似选项行距解析出错，本题可能只点中一行。")

    def _note_answer_miss(self, ctx):
        """记一次“这道题读不到答案”，返回 True 表示同一题已经试够次数了。

        真机 11-25：AI 只回了一个裸字母 C，整页 OCR 连漏四轮，而每轮都会
        把同一道题再发一遍，对话越堆越长、越难认出答案。所以同一题重发
        `AI_ANSWER_MAX_MISS` 次仍没有答案就别再磨——**到这里只报告**，
        收不收工由调用方决定（S12：超能模式下回列表换科目，见
        `_supermode_skip_subject()`；经典流程与手动上限仍直接停）。
        """
        ctx["miss"] = ctx.get("miss", 0) + 1
        if ctx["miss"] >= AI_ANSWER_MAX_MISS:
            return True
        self._log(f"未读取到有效答案，本轮跳过（同一题第 {ctx['miss']} 次），"
                  "下一轮将换问法重发。")
        return False

    # ==================================================================
    # 视觉（S4.2 起住在 core/vision.py，这里只负责转交与兜底）
    # ==================================================================
    def _parse_page(self, frame, ocr_lines):
        """解析答题页：全屏结果 → 竖带补槽位 → 末行探针，均见 core.vision。"""
        frame_h, frame_w = frame.shape[:2]
        return self.vision.parse_page(frame, ocr_lines, frame_w, frame_h)

    def _ocr(self, frame):
        """跑一次 OCR（带帧缓存）；引擎内部异常只记一条日志，不炸线程。"""
        try:
            return self.vision.ocr_frame(frame) or None
        except Exception as e:
            self._log(f"OCR 调用异常：{e}")
            return None

    def _snapshot(self):
        """现截一帧 + OCR，返回 (frame, lines)；失败为 (None, None)。"""
        frame = self.device.screencap()
        if frame is None:
            return None, None
        return frame, self._ocr(frame)

    # ==================================================================
    # CDP 取题（S7.8）
    # ==================================================================
    def _dom_quiz(self):
        """用 CDP 从 WebView 的 DOM 取题干与选项；不可用或读不全返回 None。

        CDP 只替换“题目从哪来”这一小段，判态、提交、判分仍走 OCR。所以这里
        任何失败都只是“这一次没取到”：说一句为什么，调用方回退
        `vision.parse_page()`，整轮照常跑下去。
        """
        if self.cdp is None:
            return None
        started = self._clock()
        try:
            data = self.cdp.quiz()
        except cdp_channel.CdpError as e:
            self._log(f"CDP 取题失败（{e}），回退 OCR 解析。")
            return None
        except Exception as e:                 # noqa: BLE001 —— 不许掀翻线程
            self._log(f"CDP 取题异常（{e}），回退 OCR 解析。")
            return None
        if not isinstance(data, dict) or not data.get("ok"):
            self._log("CDP 没读出答题页（这一屏可能不是答题页），回退 OCR 解析。")
            return None
        stem, options = _dom_question(data)
        if not stem or len(options) < 2:
            self._log("CDP 读到的题目不完整（题干 %d 字、选项 %d 个），"
                      "回退 OCR 解析。" % (len(stem), len(options)))
            return None
        self._log("CDP 取题：%s %s，%d 个选项（%.0f ms）"
                  % (data.get("type") or "?", data.get("index") or "?",
                     len(options), (self._clock() - started) * 1000))
        return stem, options

    def _close_cdp(self):
        """收 CDP 连接与端口转发；没有、已关过、收尾失败都只记一行。"""
        if self.cdp is None:
            return
        close = getattr(self.cdp, "close", None)
        if close is None:
            return
        try:
            close()
        except Exception as e:                 # noqa: BLE001 —— 收尾不许抛
            self._log(f"CDP 收尾失败（可忽略）：{e}")

    # ==================================================================
    # 长题：滚动采集与搜索点击（S4.4）
    # ==================================================================
    def _scroll_page(self, frame_w, frame_h, reverse=False):
        """滑动答题页。默认上滑使页面下滚（露出下方内容），reverse 反向。"""
        self.device.scroll(frame_w, frame_h, reverse=reverse)
        self._wait(SCROLL_SETTLE_S)

    def _collect_scrolled(self, question_text, option_pos, frame_w, frame_h,
                          prev_lines):
        """长题滚动采集：逐屏下滚，合并选项与题干尾部。

        页面从顶部加载，首帧题干完整；滚动只为补齐被挤出屏幕的选项，
        顺带把极端情况下滚出屏幕底部的题干尾部拼接进来。同时记录
        “字母 -> 第几屏”，供点击时直接滚到目标位置（不必从句首往下爬）。
        """
        self.scrolled_down = 0
        self.scroll_index = {ch: 0 for ch in option_pos}
        prev_texts = {t for _, t in prev_lines}
        for _ in range(MAX_LONG_Q_SCROLLS):
            if self.stop_event.is_set():
                break
            self._scroll_page(frame_w, frame_h)
            self.scrolled_down += 1
            frame, lines = self._snapshot()
            if frame is None or not lines:
                continue
            q_new, opts_new = self._parse_page(frame, lines)
            added = 0
            for letter, info in opts_new.items():
                old = option_pos.get(letter)
                if info["text"] and (old is None or not old["text"]):
                    option_pos[letter] = info
                    added += 1
                if letter not in self.scroll_index and info["text"]:
                    self.scroll_index[letter] = self.scrolled_down
            # 题干尾部拼接（去整句重复；局部重叠允许少量冗余）
            if q_new and q_new not in question_text \
                    and question_text not in q_new:
                question_text = (question_text + " " + q_new).strip()
            # 到底检测：既没新选项、也没新文本 = 页面未再滚动
            cur_texts = {t for _, t in lines}
            new_texts = cur_texts - prev_texts
            if not added and not new_texts:
                self._log("滚动后页面无新增内容，判定已到页末，停止采集。")
                break
            prev_texts |= cur_texts
        self._log(f"滚动采集完成，共下滚 {self.scrolled_down} 屏，选项："
                 + ",".join(sorted(option_pos)))
        return question_text, option_pos

    def _find_option(self, letter, frame_w):
        """现截一屏，找指定字母的选项，返回点击坐标或 None。"""
        frame, lines = self._snapshot()
        if frame is None or not lines:
            return None
        return self.vision.find_option(letter, lines, frame_w)

    def _scroll_to_screen(self, letter, target, rel, frame_w, frame_h):
        """滚到第 target 屏并定位字母，返回 (点击坐标或 None, 当前屏号)。

        定位失败时在相邻屏各试一次，覆盖“选项刚好跨屏”造成的偏差。
        """
        while rel != target and not self.stop_event.is_set():
            reverse = target < rel
            self._scroll_page(frame_w, frame_h, reverse=reverse)
            rel += -1 if reverse else 1
        pos = self._find_option(letter, frame_w)
        if pos is None and rel > 0:
            self._scroll_page(frame_w, frame_h, reverse=True)
            rel -= 1
            pos = self._find_option(letter, frame_w)
        if pos is None and rel < MAX_LONG_Q_SCROLLS:
            self._scroll_page(frame_w, frame_h)
            rel += 1
            pos = self._find_option(letter, frame_w)
        return pos, rel

    def _click_answers_scrolled(self, answer, frame_w, frame_h, clicked, tapped):
        """长题模式：按字母所在屏号滚到目标位置再点击；找不到则弃题点 A。"""
        rel = self.scrolled_down      # 相对页面顶部的下滚屏数
        index = self.scroll_index
        step_s = self._delay_s(self.cfg.step_ms, AUTO_STEP_MS)
        # 先点离当前屏最近的字母，减少来回滚动
        ordered = sorted(answer,
                         key=lambda ch: (abs(index.get(ch, rel) - rel), ch))
        for ch in ordered:
            if self.stop_event.is_set():
                return False
            if ch in clicked:
                self._log(f"选项 {ch} 已点击过，跳过重复点击。")
                continue
            pos, rel = self._scroll_to_screen(ch, index.get(ch, rel), rel,
                                              frame_w, frame_h)
            if pos is None:
                self._log(f"滚动后仍未找到选项 {ch}，放弃本题，改点 A 提交。")
                pos, rel = self._scroll_to_screen("A", 0, rel,
                                                  frame_w, frame_h)
                if pos is None:
                    return False
            if self._same_row_tapped(ch, pos, tapped):
                continue
            if not self.device.tap(pos, f"选项 {ch}"):
                return False
            clicked.add(ch)
            tapped[ch] = pos
            if self._wait(step_s):
                return False
        return True

    # ==================================================================
    # 提交与判分页补读（S4.4）
    # ==================================================================
    def _wait_and_submit(self, timeout_s):
        """等待“确定”按钮出现并点击；超时则放弃本轮。"""
        deadline = self._clock() + max(timeout_s, 2.0)
        while self._clock() < deadline:
            if self.stop_event.is_set():
                return False
            frame, lines = self._snapshot()
            if frame is not None and lines:
                state, pos = page_state.detect_state(lines, frame.shape[0])
                if state == STATE_SUBMITTED and pos:
                    return self._tap(pos, SUBMIT_BTN)
                if state == STATE_RESULT:
                    self._log("页面已直接进入判分页，跳过提交。")
                    return True
            if self._wait(SUBMIT_POLL_S):
                return False
        self._log("等待“确定”按钮超时。")
        return False

    def _reveal_correct_answer(self, frame, lines, correct):
        """判分页答案在屏外时下滚一屏再读，返回 (frame, lines, correct)。

        真机 006/008 两张判分页的「正确答案：X」正好被切在屏幕下沿之外，
        整页 OCR 与标签行重认都取不到，导出的那一行只能写“未识别到正确答案”。
        此时补一次下滚再读：代价是滚动 + 一个“滚动后延时”，只在读不到
        答案时才发生；读到后返回新帧，截图也存能看到答案的那一屏。

        注意：判重指纹用的是滚动前的行（在调用本方法前已算），所以下滚
        不会把同一张判分页变成两个指纹。
        """
        if frame is None or correct:
            return frame, lines, correct
        frame_h, frame_w = frame.shape[:2]
        self._log("本屏未读到正确答案，下滚一屏再读。")
        self._scroll_page(frame_w, frame_h)
        if self._wait(self._delay_s(self.cfg.scroll_settle_ms,
                                    AUTO_SCROLL_SETTLE_MS)):
            return frame, lines, correct
        new_frame, new_lines = self._snapshot()
        if new_frame is None or not new_lines:
            return frame, lines, correct
        found = self.vision.correct_answer(new_frame, new_lines)
        if not found:
            self._log("滚动后仍未读到正确答案。")
            return frame, lines, correct
        self._log(f"滚动后读到正确答案：{found}")
        return new_frame, new_lines, found

    # ==================================================================
    # 内部小工具
    # ==================================================================
    def _log(self, message):
        emit(self.hooks, "on_log", message)

    def _emit_stats(self):
        emit(self.hooks, "on_stats", dict(self.stats))

    def _wait(self, seconds):
        """可打断的等待；返回 True 表示已被要求停止。"""
        if self.stop_event.is_set():
            return True
        if seconds <= 0:
            return False
        if self._waiter is not None:
            self._waiter(seconds)
            return self.stop_event.is_set()
        return self.stop_event.wait(seconds)

    # ==================================================================
    # 延时与上限（S10）
    # ==================================================================
    def _delay_s(self, fixed_ms, auto_ms):
        """这一处的等待秒数：自动模式吃程序给的下限，手动模式吃参数页滑条。"""
        if getattr(self.cfg, "delay_auto", False):
            return auto_ms / 1000.0
        return fixed_ms / 1000.0

    def _submit_wait_s(self):
        """等「确定」出现的窗口。自动模式给宽一点也不会慢：出现就立刻点。"""
        if getattr(self.cfg, "delay_auto", False):
            return AUTO_SUBMIT_WAIT_S
        return self.cfg.click_response_ms / 1000.0

    def _limit_now(self):
        """`(上限, 科目标记)`。

        手动上限全程累计（标记恒 0）；超能模式的自动上限**按科目**算（S11），
        标记用编排的 `token`：同一科目里答完一组、回列表重进同一张卡，token
        不变，基线也就不会重置（2026-12-02 真机把 50 题刷成 59 题就是这里）。
        """
        manual = int(getattr(self.cfg, "question_limit", 0) or 0)
        if getattr(self.cfg, "question_limit_enabled", True):
            return manual, 0
        if self.flow is None or not hasattr(self.flow, "auto_limit"):
            return manual, 0
        auto = int(self.flow.auto_limit() or 0)
        if not auto:
            # 识别还没到位：先按手动值守一道，别放着无限跑
            return manual, 0
        return auto, int(getattr(self.flow, "token", 0) or 0)

    def _limit_reached(self):
        """到上限了没；到点记一行原因并返回 True。"""
        limit, mark = self._limit_now()
        if not limit:
            return False
        if mark and (mark, limit) != self._limit_mark:
            # 换了科目：上限与基线一起换。累计已答直接比新上限的话，
            # 第二个科目一进去就“已超额”，等于只答第一个
            self._limit_mark = (mark, limit)
            self._limit_base = self.stats["answered"]
            self._log(f"超能模式：「{self._subject_name()}」本次上限 {limit} 题"
                      f"（从第 {self._limit_base + 1} 题起算）。")
        if self.stats["answered"] - self._limit_base >= limit:
            self._log(f"已完成 {self.stats['answered']} 题，"
                      f"达到「{self._subject_name()}」本次上限 {limit} 题。")
            return True
        return False

    def _subject_name(self):
        """日志用：当前科目名；没有编排时是手动上限。"""
        return getattr(self.flow, "subject", "") or "手动"

    def _tap(self, pos, name):
        """点一下并等点击响应延时；返回 True 表示点成功且未被打断。"""
        if not self.device.tap(pos, name):
            return False
        return not self._wait(self._delay_s(self.cfg.click_response_ms,
                                            AUTO_CLICK_RESPONSE_MS))

    def _enter_state(self, state, target, line_count):
        """状态变化时发 on_state 并打一行日志（未变化时保持安静）。"""
        if state == self.state:
            return False
        prev, self.state = self.state, state
        emit(self.hooks, "on_state", state, prev)
        note = self.vision.ocr_note()
        where = (f"，按钮中心 ({int(target[0])}, {int(target[1])})"
                 if target else "")
        self._log(f"页面状态：{state}（本页 OCR {line_count} 行{note}）{where}")
        return True

    def _compare_answer(self, correct):
        """把本题判分结果与我方作答对一下，只打日志。"""
        if not self.last_answer:
            return
        mine = normalize_answer(self.last_answer)
        theirs = normalize_answer(correct)
        self._log(f"作答对比：我方 {mine} / 正确答案 {theirs}"
                  + ("，一致。" if mine == theirs else "，不一致。"))
        tapped = "".join(sorted(self.last_tapped or {}))
        if tapped and tapped != mine:
            self._log(f"实际点击的字母是 {tapped}")

    def _same_row_tapped(self, letter, pos, tapped):
        """这一行是否已经被别的字母点过；是则跳过，免得把选中反选掉。"""
        for other, other_pos in tapped.items():
            if _same_row(pos, other_pos):
                self._log(f"选项 {letter} 与已点击的 {other} 落在同一行"
                          f"（{int(pos[0])},{int(pos[1])}），跳过以免反选。")
                return True
        return False
