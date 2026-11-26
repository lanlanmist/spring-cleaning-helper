# -*- coding: utf-8 -*-
"""调试叠加层：把"程序眼里的页面"画在一张截图上。

只做几何绘制，不认识 Tk / Qt，也不做任何 IO——喂图进来、返图出去。
这样同一份 debug 数据既能被离线工具（tools/replay.py）画成 PNG 留档，
也能在 V4 的 QML 预览里用 QPainter 重画，不必写两套逻辑。

S5.3 起，"同一套几何"落到代码上：坐标、线宽、半径、虚线分段全部由本模块
的纯函数给出（`line_widths` / `band_box` / `ocr_polylines` / `slot_rows` /
`slot_label_pos` / `click_marker` / `label_layout` / `dashed_segments`）。
PIL 这条路径用它们画位图，Qt 那条路径（ui/preview_item.py）用它们画
QPainter——颜色可以抄常量，坐标抄歪了没人发现，所以坐标不许各写一遍。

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
DASH = 10                   # 竖带虚线：实线段长度（原图像素，不随 scale 缩）
GAP = 6                     # 竖带虚线：间隔长度


# ----------------------------------------------------------------------
# 几何：只算坐标与尺寸，不碰画笔。PIL 与 Qt 两条路径都调这里。
# ----------------------------------------------------------------------
def line_widths(scale=1.0):
    """(粗线, 细线) 两档画笔宽度，单位原图像素。"""
    return max(1, int(round(2 * scale))), max(1, int(round(1 * scale)))


def band_box(debug):
    """左侧选项竖带 (x0, y0, x1, y1)；缺字段返回 None。"""
    band = (debug or {}).get("band")
    if not band:
        return None
    return tuple(int(round(float(v))) for v in band)


def ocr_polylines(debug):
    """每个 OCR 框的点序列，兼容 `(box, text)` 与裸 box；非法项跳过。"""
    out = []
    for item in (debug or {}).get("ocr_boxes") or []:
        box = item
        if (isinstance(item, (list, tuple)) and len(item) == 2
                and isinstance(item[1], str)):
            box = item[0]
        if not isinstance(box, (list, tuple)) or len(box) < 3:
            continue
        pts = [(float(p[0]), float(p[1])) for p in box
               if isinstance(p, (list, tuple)) and len(p) >= 2]
        if len(pts) >= 3:
            out.append(pts)
    return out


def slot_rows(debug, img_w):
    """[(letter, x0, x1, y)]：槽位横线两端与行中心 y。

    没有竖带时右端取图宽的 20%，与统计竖带比例同口径。
    """
    band = band_box(debug)
    x0 = band[0] if band else 0
    x1 = band[2] if band else int(img_w * 0.2)
    rows = []
    for letter, cy in (debug or {}).get("slots") or []:
        rows.append((str(letter), x0, x1, int(round(float(cy)))))
    return rows


def slot_label_pos(x0, y, scale=1.0):
    """槽位字母左上角：压在线的上方、贴着竖带左缘。"""
    return x0 + int(2 * scale), y - int(14 * scale)


def click_marker(debug, scale=1.0):
    """(cx, cy, r, arm)：点击圆圈半径与十字臂长；无点击返回 None。"""
    click = (debug or {}).get("click")
    if not click:
        return None
    r = CLICK_RADIUS * max(scale, 0.5)
    return float(click[0]), float(click[1]), r, r * 1.8


def label_layout(scale=1.0, text_w=0, text_h=0):
    """左上角状态胶囊：(left, top, 宽, 高, pad_x, pad_y)。"""
    pad_x = int(8 * scale)
    pad_y = int(4 * scale)
    left = int(8 * scale)
    top = int(8 * scale)
    return left, top, text_w + pad_x * 2, text_h + pad_y * 2, pad_x, pad_y


def dashed_segments(p0, p1, dash=DASH, gap=GAP):
    """把一条线切成虚线，返回 [(x0, y0, x1, y1), ...]。"""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist <= 0:
        return []
    ux, uy = dx / dist, dy / dist
    out = []
    pos = 0.0
    while pos < dist:
        end = min(pos + dash, dist)
        out.append((p0[0] + ux * pos, p0[1] + uy * pos,
                    p0[0] + ux * end, p0[1] + uy * end))
        pos = end + gap
    return out


def render_overlay(img, debug, scale=1.0):
    """在 img 的副本上绘制调试叠加层，返回新的 RGB 图像。"""
    out = img.convert("RGB").copy()
    draw = ImageDraw.Draw(out, "RGBA")
    width, thin = line_widths(scale)
    debug = debug or {}

    band = band_box(debug)
    if band:
        draw.rectangle(list(band), fill=COLOR_BAND + (BAND_FILL_ALPHA,))
        _dashed_rect(draw, band, COLOR_BAND, width=width)

    for pts in ocr_polylines(debug):
        draw.line(pts + [pts[0]], fill=COLOR_OCR, width=thin, joint="curve")

    for letter, x0, x1, y in slot_rows(debug, out.size[0]):
        draw.line([(x0, y), (x1, y)], fill=COLOR_SLOT, width=width)
        lx, ly = slot_label_pos(x0, y, scale)
        _text(draw, (lx, ly), letter, COLOR_SLOT, scale)

    marker = click_marker(debug, scale)
    if marker:
        cx, cy, r, arm = marker
        draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                     outline=COLOR_CLICK, width=width)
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
    try:
        x0, y0, x1, y1 = draw.textbbox((0, 0), text)
    except (AttributeError, OSError, ValueError):
        x0, y0, x1, y1 = 0, 0, len(text) * 6, 11
    left, top, w, h, pad_x, pad_y = label_layout(scale, x1 - x0, y1 - y0)
    draw.rectangle([left, top, left + w, top + h],
                   fill=COLOR_LABEL_BG + (210,))
    _text(draw, (left + pad_x, top + pad_y), text, COLOR_LABEL_FG, scale)


def _dashed_rect(draw, box, color, width=2):
    x0, y0, x1, y1 = [float(v) for v in box]
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    for i in range(4):
        for seg in dashed_segments(corners[i], corners[(i + 1) % 4]):
            draw.line([(seg[0], seg[1]), (seg[2], seg[3])],
                      fill=color, width=width)


def save_overlay(img, debug, path, scale=1.0):
    """渲染并落盘，便于事后翻图。返回写入的路径。"""
    render_overlay(img, debug, scale).save(path)
    return path
