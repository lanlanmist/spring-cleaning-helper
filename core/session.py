# -*- coding: utf-8 -*-
"""状态机门面：截图 → 判态 → 答题 / 提交 / 翻页（V4 S4.1）。

和 V3.4 的 `automation.AutomationMixin` 做的是同一件事，区别只在依赖：

- 手机：只认注入进来的 `Device`（`.screencap() / .tap() / .swipe()`），
  不认识 adb、锁与 `AdbError`；
- 界面：只认 `hooks` 的四个回调（`core/hooks.py`），不认识 Tk；
- 答案来源：只认注入的 `answerer(question, options) -> "B"` 函数，
  S4.3 再把它接到剪贴板 + pyautogui 上；
- OCR：只认注入的 `ocr(frame) -> [(box, text)]`；不注入时走真实引擎。

于是“跑 5 题”在测试里就是：`FakeAdb(10 张真机帧) + load_replay() 的 OCR
行 + 一个按题库作答的 answerer`，全程秒级、不碰手机。

**这一拍有意留空的三块**（都已在 V4_PLAN §9.1 排好拍数）：

1. 竖带补槽位、末行探针、判分页标签行重认 —— S4.2 随 `core/vision.py` 搬；
2. AI 发送/滚动/提纯与换问法重发 —— S4.3；
3. 长题滚动采集、判分页下滚补读、提交轮询（`_wait_and_submit`）、题目导出
   —— S4.4。提交这一步暂时交给主循环的 `submitted` 分支兜住：真机点完选项
   后“确定”出现，下一轮就会看到并点掉，只是比原来的轮询晚一轮（≤0.5s）。
"""

import re
import threading
import time

from app_state import (STATE_GROUP_END, STATE_QUESTION, STATE_RESULT,
                       STATE_SUBMITTED, STATE_UNKNOWN)
from config import (MAX_CONSECUTIVE_FAILURES, SAME_ROW_X, SAME_ROW_Y,
                    WORD_FINISH, WORD_LOADING)
from core import band as page_band
from core import state as page_state
from core.device import Device
from core.hooks import (FRAME_OTHER, FRAME_QUESTION, FRAME_RESULT,
                        NULL_HOOKS, emit)
from layout_profile import DEFAULT_LAYOUT
from quiz_parser import parse_question_page

IDLE_S = 0.5            # 两轮之间的间隔（与 V3.4 的 _main_loop 一致）
GROUP_END_BTN = "再来一组"
SUBMIT_BTN = "确定"

# 页面状态 → on_frame 的 role（未知状态归 other）
ROLE_OF_STATE = {
    STATE_QUESTION: FRAME_QUESTION,
    STATE_RESULT: FRAME_RESULT,
    STATE_SUBMITTED: FRAME_OTHER,
    STATE_GROUP_END: FRAME_OTHER,
    STATE_UNKNOWN: FRAME_OTHER,
}


def _engine_ocr(frame):
    """默认 OCR：真实引擎 + 抹水印（导入放在函数里，测试不必加载模型）。"""
    from core.ocr.base import text_lines
    from image_clean import remove_watermark
    from ocr_engine import get_ocr

    return text_lines(get_ocr().ocr(remove_watermark(frame), cls=False))


def _no_answerer(question, options):
    """未注入答案来源时的占位：说明原因并当作“读不到答案”。"""
    return None


def _normalize(text):
    """答案归一化：只保留 A-H 去重排序，用于比较两个答案。"""
    return "".join(sorted(set(re.sub(r"[^A-H]", "", (text or "").upper()))))


def _clean_answer(text):
    """AI 回的原样字母串 → 去噪、去重保序（“A,C” 与 “AC” 等价）。"""
    letters = re.sub(r"[^A-H]", "", (text or "").upper())
    return "".join(dict.fromkeys(letters))


def _question_key(question_text, options):
    """同一题的识别指纹：归一化题干 + 选项字母集合。"""
    norm = re.sub(r"[\s\W_]+", "", (question_text or "").upper())[:60]
    return f"{norm}|{''.join(sorted(options))}"


def _result_fingerprint(ocr_lines, correct):
    """判分页指纹：正确答案 + 最长文本行（题干代表），用于识别未翻页。"""
    texts = [t.strip() for _, t in ocr_lines
             if t.strip() and WORD_LOADING not in t]
    main_line = max(texts, key=len) if texts else ""
    if len(main_line) < 8:
        return None
    return f"{correct or ''}::{main_line}"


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


class Session:
    """一次自动化运行的完整现场：状态机 + 统计 + 跨轮记忆。"""

    def __init__(self, adb, config, hooks=None, *, ocr=None, answerer=None,
                 device=None, clock=None, waiter=None):
        self.cfg = config
        self.hooks = hooks if hooks is not None else NULL_HOOKS
        self._ocr_fn = ocr if ocr is not None else _engine_ocr
        self.answerer = answerer if answerer is not None else _no_answerer
        self.device = device if device is not None else Device(adb, self.hooks)
        self._clock = clock if clock is not None else time.monotonic
        self._waiter = waiter          # 测试注入；产品里用 stop_event.wait

        self.stop_event = threading.Event()
        self.is_running = False
        self.stats = {"answered": 0}
        self.state = None

        # --- 跨轮现场（V3.4 散在 OCRApp 上的那几项） ---
        self.answer_ctx = None      # {"key", "answer", "clicked", "tapped"}
        self.last_answer = None     # 上一题我方作答，用于与正确答案对比
        self.last_tapped = {}       # 真正点下去的字母 → 坐标
        self.pending_record = None  # 答题页暂存，等判分页补上正确答案
        self.last_result_fp = None  # 上一张判分页指纹
        self.last_ocr_ms = None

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
            while not self.stop_event.is_set():
                rounds += 1
                if self.run_once():
                    failures = 0
                else:
                    failures += 1
                    if failures >= MAX_CONSECUTIVE_FAILURES:
                        self._log(f"连续 {failures} 轮失败，自动停止。")
                        break
                limit = getattr(self.cfg, "question_limit", 0) or 0
                if limit and self.stats["answered"] >= limit:
                    self._log(f"已完成 {self.stats['answered']} 题，"
                              "达到上限，自动停止。")
                    break
                if max_rounds and rounds >= max_rounds:
                    break
                if self._wait(IDLE_S):
                    break
        except Exception as e:                 # 兜底：不让线程静默挂死
            self._log(f"任务异常终止：{e}")
        finally:
            self.is_running = False
            self._log(f">>> 自动化已安全停止，本次共完成 "
                      f"{self.stats['answered']} 题。")
        return self.stats["answered"]

    def run_once(self):
        """执行一轮：截图 + OCR 判态并处理。返回 True 表示本轮成功。"""
        frame = self.device.screencap()
        if frame is None:
            return False
        lines = self._ocr(frame)
        if not lines:
            self._log("OCR 识别失败或无内容。")
            return False

        state, target = page_state.detect_state(lines, frame.shape[0])
        self._enter_state(state, target, len(lines))
        emit(self.hooks, "on_frame", frame,
             ROLE_OF_STATE.get(state, FRAME_OTHER))

        if state == STATE_GROUP_END:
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

        self._log("当前页面无法识别，请确认手机处于答题 APP。")
        return False

    # ==================================================================
    # 各状态分支
    # ==================================================================
    def _handle_result(self, frame, lines, target):
        """判分页：读答案、记账、与作答对比，然后点“下一题 / 完成”。"""
        correct = page_state.extract_correct_answer(lines)
        fingerprint = _result_fingerprint(lines, correct)
        repeated = (fingerprint is not None
                    and fingerprint == self.last_result_fp)
        if fingerprint is not None:
            self.last_result_fp = fingerprint

        if repeated:
            self._log("判分页与上一轮相同，判定为未翻页，重新点击按钮。")
        else:
            self.stats["answered"] += 1
            self._emit_stats()
            if correct:
                self._log(f"本题正确答案：{correct}")
                self._compare_answer(correct)
            # 答案被切在屏幕下沿外时的下滚补读（V3.4 _reveal_correct_answer）
            # 随 automation 在 S4.4 搬入
            self.answer_ctx = None

        btn = "完成" if _has_finish_button(lines, frame.shape[0]) else "下一题"
        return self._tap(target, btn)

    def _handle_question(self, frame, lines):
        """答题页：解析 → 取答案（注入）→ 逐个点击选项。"""
        frame_h, frame_w = frame.shape[:2]
        question_text, option_pos = self._parse_page(lines, frame_w, frame_h)
        if not question_text and not option_pos:
            self._log("未能解析出题干或选项，本轮跳过。")
            return False

        if len(option_pos) < 2 or not page_band.letters_continuous(option_pos):
            self._log(f"仅检出 {len(option_pos)} 个选项（"
                      f"{','.join(sorted(option_pos)) or '无'}），"
                      "长题滚动采集在 S4.4 接入，本轮按已识别选项继续。")

        self._log(f"识别题目：{question_text[:60]}...")
        for letter, info in sorted(option_pos.items()):
            self._log(f"  选项 {letter}: {info['text'] or '（未识别到文本）'}")
        self._log("选项坐标：" + str(
            {k: (int(v["pos"][0]), int(v["pos"][1]))
             for k, v in sorted(option_pos.items())}))

        ctx = self.answer_ctx
        key = _question_key(question_text, option_pos)
        if ctx is None or ctx["key"] != key:
            ctx = {"key": key, "answer": None, "clicked": set(), "tapped": {}}
            self.answer_ctx = ctx
            # 与 ctx 共享同一个 dict：判分页那时 ctx 已清空，还要靠它说
            # “屏幕上真选中了哪几个”
            self.last_tapped = ctx["tapped"]

        answer = ctx["answer"]
        if answer:
            self._log(f"同一题再次进入，复用上次答案：{answer}，"
                      f"已点击：{','.join(sorted(ctx['clicked'])) or '无'}")
        else:
            if self.answerer is _no_answerer:
                self._log("尚未接入答案来源（S4.3 接入），无法作答。")
                return False
            answer = _clean_answer(self.answerer(question_text, option_pos))
            if not answer:
                self._log("未读取到有效答案，本轮跳过。")
                return False
            ctx["answer"] = answer
            self._log(f"解析后答案：{answer}")
        self.last_answer = answer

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
            if self._wait(self.cfg.step_ms / 1000.0):
                return False

        # 判分页只读得到正确答案，题干/选项要在这里先存下来（S4.4 接导出）
        self.pending_record = {
            "time": time.strftime("%H:%M:%S"),
            "question": question_text,
            "options": {letter: info["text"]
                        for letter, info in option_pos.items()},
        }
        return True

    # ==================================================================
    # 视觉（S4.2 搬到 core/vision.py）
    # ==================================================================
    def _parse_page(self, ocr_lines, frame_w, frame_h):
        """解析答题页。竖带补槽位与末行探针随 S4.2 的 core/vision.py 接入。"""
        question_text, options = parse_question_page(ocr_lines,
                                                     frame_w, frame_h)
        if not page_band.options_complete(options, question_text):
            self._log("选项不齐，竖带补槽位在 S4.2 接入，本轮按已识别选项继续。")
        return question_text, options

    def _ocr(self, frame):
        """跑一次 OCR 并记下耗时（日志里“页面状态”那行要用）。"""
        started = self._clock()
        try:
            lines = self._ocr_fn(frame)
        except Exception as e:                 # OCR 引擎内部异常也不该炸线程
            self._log(f"OCR 调用异常：{e}")
            return None
        self.last_ocr_ms = (self._clock() - started) * 1000.0
        return lines or None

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

    def _tap(self, pos, name):
        """点一下并等点击响应延时；返回 True 表示点成功且未被打断。"""
        if not self.device.tap(pos, name):
            return False
        return not self._wait(self.cfg.click_response_ms / 1000.0)

    def _enter_state(self, state, target, line_count):
        """状态变化时发 on_state 并打一行日志（未变化时保持安静）。"""
        if state == self.state:
            return False
        prev, self.state = self.state, state
        emit(self.hooks, "on_state", state, prev)
        note = (f"，耗时 {self.last_ocr_ms:.0f}ms"
                if self.last_ocr_ms is not None else "")
        where = (f"，按钮中心 ({int(target[0])}, {int(target[1])})"
                 if target else "")
        self._log(f"页面状态：{state}（本页 OCR {line_count} 行{note}）{where}")
        return True

    def _compare_answer(self, correct):
        """把本题判分结果与我方作答对一下，只打日志。"""
        if not self.last_answer:
            return
        mine = _normalize(self.last_answer)
        theirs = _normalize(correct)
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
