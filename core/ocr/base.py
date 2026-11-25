# -*- coding: utf-8 -*-
"""OCR 引擎协议：只规定“吃一张图像数组，吐带四点坐标的文本行”。

产品代码（vision / tools 里的回放与金标核对）只认这一层协议，具体是
PaddleOCR 还是 RapidOCR 由 core.ocr.get_engine 按 params.json 决定。
行结构统一成 (box, (text, score))：
  box   四个 [x, y] 点，从左上起顺时针，坐标系与原图一致（放大过的引擎负责还原）；
  score 识别置信度，纯 float（便于 JSON 落盘做金标）。
空页返回 []，不返回 None——调用方不必再判空。
"""

from typing import List, Protocol, Sequence, Tuple

Box = Sequence[Sequence[float]]
Line = Tuple[Box, Tuple[str, float]]


class OcrEngine(Protocol):
    """所有 OCR 适配器的最小接口。"""

    name: str

    def ocr(self, frame, cls: bool = False) -> List[Line]:
        """识别整帧，返回按 OCR 输出顺序排列的文本行。

        `cls` 只为兼容 PaddleOCR 的文本方向分类开关；没有对应实现的引擎忽略它。
        """


def text_lines(lines):
    """只保留 (box, text)：解析层与回放/金标工具只关心文字，不看置信度。"""
    return [(box, text) for box, (text, _score) in lines or ()]
