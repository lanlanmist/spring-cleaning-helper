# -*- coding: utf-8 -*-
"""调试叠加层：把"程序眼里的页面"画在一张截图上。

只做几何绘制，不认识 Tk / Qt，也不做任何 IO——喂图进来、返图出去。
这样同一份 debug 数据既能被离线工具（tools/replay.py）画成 PNG 留档，
也能在 V4 的 QML 预览里用 QPainter 重画，不必写两套逻辑。

debug 结构（字段可缺省，缺了就不画）::

    {"ocr_boxes": [(box, text), ...],   # 全屏 OCR 的每个文本框
     "band":      (x0, y0, x1, y1),     # 左侧选项字母竖带
     "slots":     [("A", 312), ...],    # 竖带拟合出的槽位（字母, 行中心 y）
     "click":     (540, 468),           # 本轮最终点击坐标
     "state":     "result"}             # 页面状态（ASCII 标签）

坐标一律使用原图坐标系；若图像已缩放，用 scale 换算线宽与字号。
文字只画 ASCII（PIL 内置位图字体不含中文字形，硬画中文会报错）。
"""

import math

from PIL import Image, ImageDraw

# 配色与 UI 主题保持同一族：绿=识别框，蓝=竖带，橙=槽位，红=点击
COLOR_OCR = (0, 200, 83)
COLOR_BAND = (74, 158, 255)
COLOR_SLOT = (255, 152, 0)
COLOR_CLICK = (229, 57, 53)
COLOR_LABEL_FG = (255, 255, 255)
COLOR_LABEL_BG = (24, 24, 28)

BAND_FILL_ALPHA = 26        # 竖带淡填充，避免压住 OCR 框
CLICK_RADIUS = 18           # 点击点圆圈半径（原图像素）


def render_overlay(img, debug, scale=1.0):
    """在 img 的副本上绘制调试叠加层，返回新的 RGB 图像。"""
    out = img.convert("RGB").copy()
    draw = ImageDraw.Draw(out, "RGBA")
    width = max(1, int(round(2 * scale)))
    thin = max(1, int(round(1 * scale)))
    debug = debug or {}

    band = debug.get("band")
    if band:
        draw.rectangle([int(round(v)) for v in band],
                       fill=COLOR_BAND + (BAND_FILL_ALPHA,))
        _dashed_rect(draw, band, COLOR_BAND, width=width)

    for item in debug.get("ocr_boxes") or []:
        # 兼容两种写法：(box, text) 或直接是 box（点序列）
        box = item[0] if (isinstance(item, (list, tuple)) and len(item) == 2
                          and isinstance(item[1], str)) else item
        if not isinstance(box, (list, tuple)) or len(box) < 3:
            continue
        pts = [(float(p[0]), float(p[1])) for p in box
               if isinstance(p, (list, tuple)) and len(p) >= 2]
        if len(pts) < 3:
            continue
        draw.line(pts + [pts[0]], fill=COLOR_OCR, width=thin, joint="curve")

    slots = debug.get("slots") or []
    band = debug.get("band")
    for letter, cy in slots:
        y = int(round(cy))
        x0 = int(round(band[0])) if band else 0
        x1 = int(round(band[2])) if band else int(out.size[0] * 0.2)
        draw.line([(x0, y), (x1, y)], fill=COLOR_SLOT, width=width)
        _text(draw, (x0 + int(2 * scale), y - int(14 * scale)), letter,
              COLOR_SLOT, scale)

    click = debug.get("click")
    if click:
        cx, cy = float(click[0]), float(click[1])
        r = CLICK_RADIUS * max(scale, 0.5)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                     outline=COLOR_CLICK, width=width)
        arm = r * 1.8
        draw.line([(cx - arm, cy), (cx + arm, cy)], fill=COLOR_CLICK,
                  width=width)
        draw.line([(cx, cy - arm), (cx, cy + arm)], fill=COLOR_CLICK,
                  width=width)

    state = debug.get("state")
    if state:
        _label(draw, f"[{str(state).upper()}]", scale)
    return out


def _text(draw, pos, text, fill, scale):
    """画 ASCII 文本；字体缺失或非 ASCII 时静默跳过，绝不让叠加层失败。"""
    try:
        draw.text(pos, str(text), fill=fill)
    except (OSError, ValueError, UnicodeEncodeError):
        pass


def _label(draw, text, scale):
    """左上角状态胶囊。"""
    pad_x = int(8 * scale)
    pad_y = int(4 * scale)
    try:
        x0, y0, x1, y1 = draw.textbbox((0, 0), text)
    except (AttributeError, OSError, ValueError):
        x0, y0, x1, y1 = 0, 0, len(text) * 6, 11
    w, h = x1 - x0, y1 - y0
    left, top = int(8 * scale), int(8 * scale)
    draw.rectangle([left, top, left + w + pad_x * 2, top + h + pad_y * 2],
                   fill=COLOR_LABEL_BG + (210,))
    _text(draw, (left + pad_x, top + pad_y), text, COLOR_LABEL_FG, scale)


def _dashed_rect(draw, box, color, width=2, dash=10, gap=6):
    x0, y0, x1, y1 = [float(v) for v in box]
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    for i in range(4):
        _dashed_line(draw, corners[i], corners[(i + 1) % 4], color,
                     width, dash, gap)


def _dashed_line(draw, p0, p1, color, width, dash, gap):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist <= 0:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        end = min(pos + dash, dist)
        draw.line([(p0[0] + ux * pos, p0[1] + uy * pos),
                   (p0[0] + ux * end, p0[1] + uy * end)],
                  fill=color, width=width)
        pos = end + gap


def save_overlay(img, debug, path, scale=1.0):
    """渲染并落盘，便于事后翻图。返回写入的路径。"""
    render_overlay(img, debug, scale).save(path)
    return path
