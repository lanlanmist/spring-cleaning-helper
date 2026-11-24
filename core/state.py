# -*- coding: utf-8 -*-
"""页面状态判定的纯函数实现（从 vision.VisionMixin 析出）。

抽出的原因：状态判定与答案提取只依赖 OCR 结果和布局比例，与设备、Tk
控件、线程统统无关。独立成模块后：

- tools/replay.py 不必实例化 Tk 外壳就能判态；
- 单元测试可以直接对着录好的 OCR 结果断言，不需要手机；
- V4 的 core 分层（S4）不必再动这块逻辑。

vision.VisionMixin 保留同名方法做一行委托，现有调用点一行都不用改。
"""

import re

from app_state import (AI_PAGE_ANSWER_WORD_RE, STATE_GROUP_END,
                       STATE_QUESTION, STATE_RESULT, STATE_SUBMITTED,
                       STATE_UNKNOWN)
from config import (WORD_CORRECT_ANSWER, WORD_FINISH, WORD_GROUP_END,
                    WORD_NEXT, WORD_SUBMIT)
from layout_profile import DEFAULT_LAYOUT
from quiz_parser import (HINT_WORD, OPTION_PREFIX_RE, QUESTION_MARKER,
                         TYPE_WORDS)


def box_center(box):
    """四点框（左上/右上/右下/左下）的中心坐标。"""
    cx = (box[0][0] + box[2][0]) / 2
    cy = (box[0][1] + box[2][1]) / 2
    return cx, cy


def detect_state(ocr_lines, frame_h, layout=DEFAULT_LAYOUT):
    """按优先级判定页面状态，返回 (state, 目标按钮中心坐标或 None)。

    确定 / 下一题 / 完成 都固定在页面顶部四分之一内（实机截图确认），
    加位置约束可避免题干或答案解析里出现同样的词时误判状态。
    """
    top_zone = frame_h * layout.button_top_ratio

    def _in_top_zone(box):
        return box_center(box)[1] <= top_zone

    for box, text in ocr_lines:
        if WORD_GROUP_END in text:
            return STATE_GROUP_END, box_center(box)
    for box, text in ocr_lines:
        # 判分页：“下一题”或本组最后一题的“完成”
        if (WORD_NEXT in text or text.strip() == WORD_FINISH) \
                and _in_top_zone(box):
            return STATE_RESULT, box_center(box)
    for box, text in ocr_lines:
        if text.strip() == WORD_SUBMIT and _in_top_zone(box):
            return STATE_SUBMITTED, box_center(box)
    # 选项前缀或"查看提示"均视为答题页（判断题可能漏检全部字母前缀）
    if any(OPTION_PREFIX_RE.match(text) or HINT_WORD in text
           for _, text in ocr_lines):
        return STATE_QUESTION, None
    # 长题页：选项前缀可能全部被挤出屏幕，用题型标签/"题目"标记兜底
    if any(any(w in text for w in TYPE_WORDS)
           or QUESTION_MARKER in text for _, text in ocr_lines):
        return STATE_QUESTION, None
    return STATE_UNKNOWN, None


def extract_correct_answer(ocr_lines):
    """从判分页取“正确答案：X”。

    只取“答案”后面紧跟的字母串：整行可能还带解析文字（如“根据 B 条
    款…”），直接 findall 会把解析里的字母也算进答案。
    """
    for _, text in ocr_lines:
        if WORD_CORRECT_ANSWER not in text:
            continue
        m = AI_PAGE_ANSWER_WORD_RE.search(text.upper())
        if not m:
            continue
        letters = re.sub(r"[,，、\s]", "", m.group(1))
        if letters:
            return ",".join(letters)
    return None
