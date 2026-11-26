# -*- coding: utf-8 -*-
"""视觉识别层（Tk 外壳侧的薄壳）。

S4.2 起，识别与解析本身住在 `core/vision.py`（只吃 `ocr` 回调与 `hooks.on_log`，
不认识 Tk、adb、`stats`）。这里只剩两类东西：

- **委托**：`_ocr_frame` / `_parse_page` / `_correct_answer` 等一行转给
  `core.vision.Vision`，调用点与返回值不变，旧 UI 照常跑；
- **仍要 adb / 截图目录的**：`_screenshot_ocr`（加锁截图+识别）、
  `_save_*_shot`（取证图落盘）、`_find_option_on_screen`（现截现找）。
  它们随 S4.3 / S4.4 的桌面驱动与会话一起搬。

`VisionMixin` 与 `core.vision.Vision` 的对应关系是“同一份逻辑、两个入口”：
本项目只允许 `core/vision.py` 里有一份实现，这里出现任何解析规则都算回归。
"""

import os
import re
import time

from PIL import Image

from adb_service import AdbError
from config import ADB_TIMEOUT, WORD_LOADING
from core import band as page_band
from core import state as page_state
from core.vision import (ANSWER_BAND_SCALE_TRIES, FRAME_CACHE_SIZE,  # noqa: F401
                         Vision, normalize_answer, question_key,
                         result_fingerprint)
from layout_profile import DEFAULT_LAYOUT


class _LogHooks:
    """把 mixin 的 `log()` 包成 hooks 协议（vision 只需要 on_log）。"""

    def __init__(self, log):
        self._log = log

    def on_log(self, message):
        self._log(message)


class VisionMixin:
    """手机截图 OCR、页面状态判定、题干与选项解析（全部委托 core.vision）。"""

    def _vision_core(self):
        """本次运行共用的 `Vision`；首次访问时绑定 `self.log` 建起来。"""
        core = getattr(self, "_vision", None)
        if core is None:
            core = self._vision = Vision(hooks=_LogHooks(self.log))
        return core

    # ------------------------------------------------------------------
    # OCR 与状态判定（委托）
    # ------------------------------------------------------------------
    def _ocr_frame(self, frame):
        return self._vision_core().ocr_frame(frame)

    def _ocr_note(self):
        return self._vision_core().ocr_note()

    def _ocr_region(self, frame, box):
        return self._vision_core().ocr_region(frame, box)

    def _detect_state(self, ocr_lines, frame_h):
        return page_state.detect_state(ocr_lines, frame_h)

    @staticmethod
    def _box_center(box):
        return page_state.box_center(box)

    @staticmethod
    def _extract_correct_answer(ocr_lines):
        """从判分页取“正确答案：X”；实现见 core.state.extract_correct_answer。"""
        return page_state.extract_correct_answer(ocr_lines)

    def _correct_answer(self, frame, ocr_lines):
        return self._vision_core().correct_answer(frame, ocr_lines)

    @staticmethod
    def _normalize_answer(text):
        return normalize_answer(text)

    @staticmethod
    def _result_fingerprint(ocr_lines, correct):
        return result_fingerprint(ocr_lines, correct)

    # ------------------------------------------------------------------
    # 答题页处理（委托）
    # ------------------------------------------------------------------
    def _parse_page(self, frame, ocr_lines, frame_w, frame_h):
        return self._vision_core().parse_page(frame, ocr_lines,
                                              frame_w, frame_h)

    @staticmethod
    def _letters_continuous(options):
        return page_band.letters_continuous(options)

    def _detect_slots(self, frame, frame_w, known=0):
        return self._vision_core().detect_slots(frame, frame_w, known)

    @staticmethod
    def _question_key(question_text, option_pos):
        return question_key(question_text, option_pos)

    # ------------------------------------------------------------------
    # 仍要“现截一张”和落盘的两件事（S4.3 / S4.4 再搬）
    # ------------------------------------------------------------------
    def _find_option_on_screen(self, letter, frame_w, frame_h):
        """当前屏 OCR 找到指定字母的选项前缀框，返回点击坐标；否则 None。"""
        _, lines = self._screenshot_ocr()
        if not lines:
            return None
        # 行首字母后可能跟 . : 、 ) 或直接结束（OCR 丢了分隔符）
        pat = re.compile(rf'^\s*{letter}\s*(?:[.。．:：、)）]|$)')
        band = frame_w * DEFAULT_LAYOUT.option_band_ratio
        cands = [box for box, text in lines if pat.match(text.strip())]
        if not cands:
            return None
        # 优先竖带内的前缀框（选项字母列）；同在竖带内取最靠上的一个，
        # 避免选项正文恰好以该字母开头时被误命中
        in_band = [box for box in cands if min(p[0] for p in box) <= band]
        box = min(in_band or cands, key=lambda b: self._box_center(b)[1])
        return frame_w / 2, self._box_center(box)[1]

    def _save_result_shot(self, frame, ocr_lines):
        """判分页截图：等"加载中"字样消失后保存到本次启动的截图目录。

        提交后服务器虽已返回判分，但"加载中"遮罩可能残留一小段时间，
        此时截图会带上遮罩——轮询等待其消失（最多约 5 秒）再存图。
        """
        for _ in range(10):
            if frame is None or not any(WORD_LOADING in t
                                        for _, t in ocr_lines):
                break
            if self._interruptible_sleep(0.5):
                return
            if self.adb_lock.acquire(timeout=ADB_TIMEOUT):
                try:
                    frame = self.adb.screencap()
                except AdbError:
                    frame = None
                finally:
                    self.adb_lock.release()
            if frame is not None:
                ocr_lines = self._ocr_frame(frame) or []
        if frame is None:
            self.log("判分截图失败：截图不可用。")
            return
        name = f"{self.stats['answered']:03d}_{time.strftime('%H%M%S')}.png"
        path = os.path.join(self._shot_dir, name)
        try:
            Image.fromarray(frame).save(path)
        except (OSError, ValueError) as e:
            self.log(f"判分截图保存失败：{e}")
            return
        self.log(f"判分截图已保存：{name}")

    def _save_question_shot(self, frame):
        """题目页截图：漏字时只能拿它对真机画面定位，文件名 q 开头与判分页区分。"""
        if frame is None or not self._shot_dir:
            return
        name = f"q{self.stats['answered'] + 1:03d}_{time.strftime('%H%M%S')}.png"
        path = os.path.join(self._shot_dir, name)
        try:
            Image.fromarray(frame).save(path)
        except (OSError, ValueError) as e:
            self.log(f"题目截图保存失败：{e}")
            return
        self.log(f"题目截图已保存：{name}")

    # ------------------------------------------------------------------
    # 截图 + OCR（长题滚动采集复用）
    # ------------------------------------------------------------------
    def _screenshot_ocr(self):
        """加锁截图 + OCR，返回 (frame, [(box, text), ...])；失败为 (None, None)。"""
        if self.adb_lock.acquire(timeout=ADB_TIMEOUT):
            try:
                frame = self.adb.screencap()
            except AdbError as e:
                self.log(f"截图失败：{e}")
                frame = None
            finally:
                self.adb_lock.release()
        else:
            return None, None
        if frame is None:
            return None, None
        return frame, self._ocr_frame(frame)
