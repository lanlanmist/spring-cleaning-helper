# -*- coding: utf-8 -*-
"""PC 侧 AI 交互（V4 S4.3）：发题、滚到页末、读答案。

从 Tk 时代的 `AiBridgeMixin` 搬出来（该类随 S5.5b 删除），外部依赖收成三样：

- `DesktopDriver`：剪贴板 / 鼠标 / 截屏六个动作。真机实现是
  `PyAutoGuiDesktop`（pyautogui + pyperclip + mss），测试用 `FakeDesktop`；
- `ocr(frame) -> [(box, text)]`：默认 `page_ocr`（引擎直读，不抹手机那层
  粉色水印——AI 页面没有水印，红色文本反而会被连带抹掉）；
- `hooks.on_log(message)`：可注入，旧 UI 传 `self.log`。

不含 Tk，也不持有标定状态：AI 页面 ROI、输入框 / 发送键 / 滚轮坐标由调用方
每次传入，同一个 `AiBridge` 可以先后服务不同的标定结果，测试也不必搭假外壳。
"""

import re
import time

import numpy as np

from app_state import (AI_PAGE_ANSWER_WORD_RE, AI_PAGE_LETTER_RE,
                       AI_PAGE_OPTION_RE)
from config import (AI_ANSWER_POLL_S, AI_ANSWER_RETRY_S, AI_RETRY_TIP,
                    AI_SCROLL_CLICKS, AI_SCROLL_UNITS, AUTO_AI_RETRY_S)
from core.hooks import NULL_HOOKS, emit
from core.ocr.base import text_lines
from core.state import box_center
from ocr_engine import get_ocr

SEND_SETTLE_S = 0.3      # 点输入框 / 粘贴后各留一点时间给页面反应
SCROLL_STEP_S = 0.05     # 每滚一格之后的间隔


def page_ocr(frame):
    """默认 OCR：整页直读，不抹水印（模块级，便于测试替换）。"""
    return text_lines(get_ocr().ocr(frame, cls=False)) or None


class DesktopDriver:
    """PC 侧的六个动作；实现方只需覆写自己用到的。

    故意用普通类而不是 Protocol：Python 3.9 的 Protocol 没有结构化子类型的
    检查优势，而继承本类还能让没覆写的方法直接报“没实现”，不是静默无操作。
    """

    def copy(self, text):
        """把 text 放进剪贴板。"""
        raise NotImplementedError

    def click(self, x, y):
        """在屏幕坐标 (x, y) 点一下。"""
        raise NotImplementedError

    def hotkey(self, *keys):
        """按组合键，如 ("ctrl", "v")。"""
        raise NotImplementedError

    def move_to(self, x, y, duration=0.2):
        """把鼠标移到 (x, y)，duration 是移动耗时（秒）。"""
        raise NotImplementedError

    def scroll(self, units, x, y):
        """在 (x, y) 处滚动 units 格（负数向下）。"""
        raise NotImplementedError

    def grab(self, roi):
        """截取屏幕矩形 roi=(x1, y1, x2, y2)，返回 BGR 帧。"""
        raise NotImplementedError


class PyAutoGuiDesktop(DesktopDriver):
    """真机驱动：pyperclip 写剪贴板、pyautogui 操作鼠标、mss 截屏。

    三个库推迟到实例化时才 import：单元测试注入 `FakeDesktop`，没必要为了
    跑一条日志断言去加载 pyautogui 的整套依赖。
    """

    def __init__(self):
        import mss
        import pyautogui
        import pyperclip
        self._mss = mss
        self._gui = pyautogui
        self._clip = pyperclip

    def copy(self, text):
        self._clip.copy(text)

    def click(self, x, y):
        self._gui.click(x, y)

    def hotkey(self, *keys):
        self._gui.hotkey(*keys)

    def move_to(self, x, y, duration=0.2):
        self._gui.moveTo(x, y, duration=duration)

    def scroll(self, units, x, y):
        self._gui.scroll(units, x=x, y=y)

    def grab(self, roi):
        x1, y1, x2, y2 = roi
        with self._mss.mss() as sct:
            shot = sct.grab({"left": x1, "top": y1,
                             "width": x2 - x1, "height": y2 - y1})
        return np.array(shot)[:, :, :3]


class AiBridge:
    """外部 AI 窗口的读与写：一次运行共用一个实例。"""

    def __init__(self, config, hooks=None, driver=None, ocr=None, waiter=None,
                 should_stop=None, shot_saver=None, clock=None):
        """
        config      : 至少提供 prompt / scroll_settle_ms / auto_scroll
        waiter      : waiter(seconds) -> bool，返回 True 表示已要求停止
        should_stop : should_stop() -> bool
        shot_saver  : shot_saver(frame)，失败存图时由外壳命名与落盘
        clock       : clock() -> 秒，轮询超时用（默认单调时钟）
        """
        self.cfg = config
        self.driver = driver or PyAutoGuiDesktop()
        self.ocr = ocr or page_ocr
        self._hooks = hooks or NULL_HOOKS
        self._waiter = waiter
        self._should_stop = should_stop or (lambda: False)
        self._shot_saver = shot_saver
        self._clock = clock or time.monotonic

    # ------------------------------------------------------------------
    # 发送与滚动
    # ------------------------------------------------------------------
    def send_question(self, question_text, input_pos, send_pos, tip=None):
        """把 Prompt + 题干贴进 AI 输入框并发送。

        `tip` 只在“上一轮没读到答案”时传：同一句话原样重发只会让对话变长、
        更难认出答案，换一种说法（要求 AI 回“答案：C”）才可能被 OCR 检出。
        """
        prompt = getattr(self.cfg, "prompt", "") or ""
        text = f"{prompt}\n{question_text}"
        if tip:
            text = f"{text}\n{tip}"
        self.driver.copy(text)
        self.driver.click(*input_pos)
        self._wait(SEND_SETTLE_S)
        self.driver.hotkey("ctrl", "v")
        self._wait(SEND_SETTLE_S)
        self.driver.click(*send_pos)
        self._log("题目已发送给外部 AI" + ("（换问法：附加强制输出格式）。"
                                        if tip else "。"))

    def scroll_to_bottom(self, scroll_pos):
        """鼠标移到对话区滚到页末；返回 True 表示期间被要求停止。

        部分 AI 网页回答后不会自动滚到页底，答案不在可见区域内，
        需先滚动暴露答案再读取。
        """
        x, y = scroll_pos
        self.driver.move_to(x, y, duration=0.2)
        for _ in range(AI_SCROLL_CLICKS):
            if self._should_stop():
                return True
            self.driver.scroll(-AI_SCROLL_UNITS, x=x, y=y)
            if self._wait(SCROLL_STEP_S):
                return True
        # 全部滚动结束后等待页面稳定，再进行 OCR 识别
        settle_ms = getattr(self.cfg, "scroll_settle_ms", 0)
        self._log(f"已滚动 AI 对话区到页末，等待 {settle_ms}ms 后识别答案 ...")
        return self._wait(settle_ms / 1000.0)

    # ------------------------------------------------------------------
    # 截图与提纯
    # ------------------------------------------------------------------
    def grab_page(self, roi):
        """截 AI 页面 ROI；未标定页面区域时返回 None。"""
        if not roi:
            return None
        x1, y1, x2, y2 = (int(v) for v in roi)
        return self.driver.grab((x1, y1, x2, y2))

    def read_answer(self, valid_letters=None, roi=None, dump=False):
        """截图整个 AI 页面并 OCR，从干扰中提纯答案字母。

        AI 会在答案前后额外说话（“已完成分析”“需要我帮你整理…吗？”、
        复制/点赞等图标行、推荐追问气泡），题目气泡内又有 A./B./C. 开头的
        选项行和大量英文干扰（Git/final 等），不能全文直接抓字母：
        1. 用已发送 Prompt 的开头文字定位当前题目气泡顶部（取页面最后一次
           出现，跳过历史轮次的气泡）；
        2. 气泡顶部以下、最低的选项前缀行视为气泡底部，答案只可能在其下方；
        3. 气泡下方取第一条“独立答案字母行”（如 "A"、"A,C"），其次兜底
           “答案：X”显式行；候选必须只由本题有效选项字母构成，
           排除孤立英文单词类误识别；
        4. 页面过长气泡已滚出屏幕时（找不到 Prompt），改取页面最下方
           一条独立答案字母行（即最近一次回答）。

        整页放大没能救回孤立单字母（实测 1.25~2 倍都会把 "C" 读丢），
        所以这里不做缩放；读不到就交给上层换问法重发。
        """
        shot = self.grab_page(roi)
        if shot is None:
            return None
        lines = [(box_center(box)[1], text)
                 for box, text in (self.ocr(shot) or [])]
                                                 # [(行中心 y, 文本), ...]
        if not lines:
            if dump:      # 整页一个字都没认出来：最需要看现场的一类失败
                self.save_page_shot(shot)
                self._log("AI 页面未识别到任何文本，已存图待查。")
            return None

        prompt_head = (getattr(self.cfg, "prompt", "") or "")[:8]
        marker_y = None
        if prompt_head:
            hit = [cy for cy, t in lines if prompt_head in t.replace(" ", "")]
            if hit:
                marker_y = max(hit)               # 当前题目气泡顶部

        floor_y = marker_y
        if marker_y is not None:
            opt_ys = [cy for cy, t in lines
                      if cy > marker_y and AI_PAGE_OPTION_RE.match(t)]
            if opt_ys:
                floor_y = max(opt_ys)             # 气泡底部 = 最低选项行

        ordered = sorted(lines, key=lambda lt: lt[0])
        if floor_y is not None:
            cands = [t for cy, t in ordered if cy > floor_y]   # 只看气泡下方
        else:
            cands = [t for cy, t in ordered]                   # 气泡离屏：全页查找

        def _scan(strict):
            """一轮扫描：strict 要求整行仅由有效选项字母构成（防英文单词
            误识别）；宽松轮则取有效选项交集。气泡可见返回最上方命中行，
            离屏返回最下方（最近一次）命中行。"""
            found = None
            for t in cands:
                up = t.upper()
                m = (AI_PAGE_LETTER_RE.match(up)
                     or AI_PAGE_ANSWER_WORD_RE.search(up))
                if not m:
                    continue
                letters = re.sub(r"[,，、\s]", "", m.group(1))
                if valid_letters:
                    if strict:
                        if not set(letters) <= set(valid_letters):
                            continue                           # 含非选项字母，判为干扰
                    else:
                        letters = "".join(c for c in letters
                                          if c in valid_letters)
                        if not letters:
                            continue
                found = (t, letters)
                if floor_y is not None:
                    return found
            return found

        hit = _scan(True)
        if hit is None:
            hit = _scan(False)
            if hit:
                self._log(f"答案行含未识别选项字母，宽松取交集：{hit[1]}")
        if hit:
            t, letters = hit
            if floor_y is None:
                self._log(f"题目气泡不在画面内，取页面最下方答案行：{t}")
            else:
                self._log(f"AI 页面答案行原文：{t}")
            return letters
        if dump:   # 最终失败时存图 + 转储页面识别文本，便于排查
            self.save_page_shot(shot)
            self._log("AI 页面 OCR 行转储：" +
                      " | ".join(t for _, t in ordered)[:300])
        return None

    def save_page_shot(self, frame):
        """失败存图：命名、目录与日志都归外壳，这里只转交一帧。"""
        if frame is None or self._shot_saver is None:
            return
        self._shot_saver(frame)

    def wait_answer(self, valid_letters, roi=None, scroll_pos=None,
                    retry_s=None):
        """轮询读取 AI 答案：固定等待期满时页面可能仍未生成完答案
        （深度检索类 AI 普遍 15 秒以上），每 AI_ANSWER_POLL_S 秒重试一次，
        最长再等 retry_s（默认 AI_ANSWER_RETRY_S）秒；勾选“自动滚动到页末”
        时每次重试前重新滚动，保证持续变长的答案保持在画面内。

        `retry_s` 是给“延时自动判定”（params.json 的 `delay_auto`）留的：
        自动模式不睡固定秒数，答案一出现就返回，窗口给大一点（AUTO_AI_RETRY_S）。
        """
        window = AI_ANSWER_RETRY_S if retry_s is None else max(0.0, float(retry_s))
        deadline = self._clock() + window
        retries = 0
        while not self._should_stop():
            answer = self.read_answer(valid_letters, roi)
            if answer:
                if retries:
                    self._log(f"答案在第 {retries + 1} 次重试识别中出现。")
                return answer
            if self._clock() >= deadline:
                break
            retries += 1
            self._log(f"答案尚未出现在页面上，{AI_ANSWER_POLL_S} 秒后重试识别…")
            if self._wait(AI_ANSWER_POLL_S):
                return None
            if getattr(self.cfg, "auto_scroll", False) and scroll_pos:
                self.scroll_to_bottom(scroll_pos)
        if self._should_stop():      # 已要求停止：不再补一次识别
            return None
        self._log(f"重试 {retries} 次仍未读到答案，转储页面文本辅助排查。")
        return self.read_answer(valid_letters, roi, dump=True)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def sleep(self, seconds):
        """可中断等待（问答流程里“等 AI 生成”用）；返回 True 表示已停止。"""
        return self._wait(seconds)

    def _wait(self, seconds):
        """可中断等待；返回 True 表示已要求停止。"""
        if self._waiter is not None:
            return bool(self._waiter(seconds))
        if self._should_stop():
            return True
        time.sleep(seconds)
        return False

    def _log(self, message):
        emit(self._hooks, "on_log", message)


class AiAnswerSource:
    """把“问一次 AI”组合成可调用对象，供 `Session` 当 `answerer` 用。

    分工：`AiBridge` 只管“怎么发、怎么读”，这里管“一题发什么、等多久、
    什么时候换问法”——即 V3.4 `_handle_question` 里剩下的那几行。

    标定坐标（`roi` / `input_pos` / `send_pos` / `scroll_pos`）在构造时
    快照；运行期重新标定要下一次启动才生效，与参数快照同一口径。
    """

    def __init__(self, bridge, config, roi=None, input_pos=None, send_pos=None,
                 scroll_pos=None, hooks=None):
        self.bridge = bridge
        self.cfg = config
        self.roi = roi
        self.input_pos = input_pos
        self.send_pos = send_pos
        self.scroll_pos = scroll_pos
        self._hooks = hooks or NULL_HOOKS

    def __call__(self, question_text, options, miss=0):
        """发给 AI 并读回答案；`miss` > 0 表示这题上一轮没读到，换问法。"""
        option_lines = "\n".join(
            f"{letter}. {info['text']}" for letter, info in options.items())
        self.bridge.send_question(f"{question_text}\n{option_lines}",
                                  self.input_pos, self.send_pos,
                                  AI_RETRY_TIP if miss else None)
        auto = bool(getattr(self.cfg, "delay_auto", False))
        wait_ms = self.cfg.ai_wait_ms
        if auto:
            # 自动：不睡固定秒数，直接进轮询读答案（读到就返回，窗口放宽）
            self._log("等待 AI 回答：自动判定，答案出现即取（最多 %.0fs）…"
                      % AUTO_AI_RETRY_S)
        else:
            self._log(f"等待 AI 回答 {wait_ms}ms ...")
            if self.bridge.sleep(wait_ms / 1000.0):
                return None
        # 部分 AI 回答后不自动滚到页末：先滚轮翻到页底露出答案
        if getattr(self.cfg, "auto_scroll", False) and self.scroll_pos:
            if self.bridge.scroll_to_bottom(self.scroll_pos):
                return None
        if auto:
            return self.bridge.wait_answer(set(options), self.roi,
                                           self.scroll_pos,
                                           retry_s=AUTO_AI_RETRY_S)
        return self.bridge.wait_answer(set(options), self.roi, self.scroll_pos)

    def _log(self, message):
        emit(self._hooks, "on_log", message)
