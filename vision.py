# -*- coding: utf-8 -*-
"""视觉识别层（Tk 外壳侧的薄壳）。

S4.2 起，识别与解析本身住在 `core/vision.py`（只吃 `ocr` 回调与 `hooks.on_log`，
不认识 Tk、adb、`stats`）。这里只剩一件事：

- **委托**：`_ocr_frame` / `_parse_page` / `_correct_answer` 等一行转给
  `core.vision.Vision`，调用点与返回值不变；

`VisionMixin` 与 `core.vision.Vision` 的对应关系是“同一份逻辑、两个入口”：
本项目只允许 `core/vision.py` 里有一份实现，这里出现任何解析规则都算回归。
原先留在本文件的“现截现找”与三类取证截图在 S4.4 已随会话搬走：截图由
`core.session.Session` 发起，命名与落盘归 `core/app.py` 的
`RunWorkspace.save_shot`（S4.5）。
"""

from core import band as page_band
from core import state as page_state
from core.hooks import LogHooks
from core.vision import (ANSWER_BAND_SCALE_TRIES, FRAME_CACHE_SIZE,  # noqa: F401
                         Vision, normalize_answer, question_key,
                         result_fingerprint)


class VisionMixin:
    """手机截图 OCR、页面状态判定、题干与选项解析（全部委托 core.vision）。"""

    def _vision_core(self):
        """本次运行共用的 `Vision`；首次访问时绑定 `self.log` 建起来。"""
        core = getattr(self, "_vision", None)
        if core is None:
            core = self._vision = Vision(hooks=LogHooks(self.log))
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

