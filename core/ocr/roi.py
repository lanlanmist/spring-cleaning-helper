# -*- coding: utf-8 -*-
"""区域识别：裁一块 → 交给引擎 → 把结果还原回整帧坐标。

存在的意义是给"整页 ROI"留钩子，而不是已经找到了省时的地方——3.2 实测
（`_snapshots/v4-s3-motion-cache/probe_roi.txt` 等）表明整页裁剪并不划算：

- 只识别上段 80%：答题页字母 5/9→7/9 看似更好，判分页答案从 10/10 掉到
  6/10，再裁到 70% 只剩 1/10（正确答案在页面下部）；
- 裁 45% 高度也只省 18% 时间：det 的输入面积由宽高比决定，rapid 的
  `limit_side_len=736`(min) 让整页固定落在 736x1635，裁掉的大多是空白行，
  而 rec 只对检出框逐行做。

所以本模块不做"按状态猜 ROI"，只提供裁剪与坐标还原这两件容易写错的事，
让竖带、标签行这类**已知区域**的识别共用一份实现。偏移必须靠自己加回去：
`quiz_parser` 与 `core.state` 都按整帧坐标算行位置，一旦忘加就会把选项行
判到页面顶部去。
"""

from core.ocr.base import text_lines


def crop(frame, box):
    """按 (x0, y0, x1, y1) 裁一块，返回 (子图, (dx, dy))；空框返回 (None, None)。

    坐标会夹到画面内（标签行外扩后可能越界），非整数先取整。子图是视图，
    调用方要连续内存（ndarray 交给 onnx）时自行 copy。
    """
    if frame is None or box is None:
        return None, None
    height, width = frame.shape[:2]
    x0 = max(0, min(width, int(box[0])))
    y0 = max(0, min(height, int(box[1])))
    x1 = max(0, min(width, int(box[2])))
    y1 = max(0, min(height, int(box[3])))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None, None
    return frame[y0:y1, x0:x1], (x0, y0)


def shift_lines(lines, dx, dy):
    """把子图坐标的识别结果平移回整帧坐标。

    `lines` 是 [(box, text), ...]（已取文字、丢了置信度的形态）；dx/dy 为 0
    时原样返回，省掉一次全量复制。
    """
    if not lines or (not dx and not dy):
        return list(lines or ())
    return [([[point[0] + dx, point[1] + dy] for point in box], text)
            for box, text in lines]


def ocr_region(engine, frame, box, cls=False):
    """识别 frame 上的 box 区域，返回整帧坐标的 [(box, text), ...]。

    引擎原始输出（带置信度）在这里就压成扁平形态：裁剪出来的行只用来
    判断文字与位置，置信度不进后续解析。也不负责抹水印：整页抹一次比逐块
    抹便宜，调用方按自己的成本挑时机。
    """
    region, offset = crop(frame, box)
    if region is None:
        return []
    dx, dy = offset
    return shift_lines(text_lines(engine.ocr(region, cls=cls)), dx, dy)
