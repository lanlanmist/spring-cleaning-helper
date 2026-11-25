# -*- coding: utf-8 -*-
"""左侧选项字母竖带的宽度自适应。

字母列横向固定在屏宽 20% 上下，但真实截图里这个比例会漂：

- 小窗口截图 / 大字号：字母右边界可能到 0.21~0.22，按基准档硬切会切掉
  字母右半边，竖带 OCR 只认出第一条、甚至一条都认不出；
- 字号较密、选项正文紧贴左侧：基准档会把正文开头并进竖带，字母框与正文
  合并成一个框（"C. for循环的三个…"），槽位正则只认纯字母框，于是中间
  那个字母（典型是 C）凭空消失。

所以不写死一个比例：按 layout.option_band_tries 依次尝试，取第一个
"从 A 起连续且至少 2 个"的槽位；都不完整时取槽位最多的那一档作保底。
基准档排在最前，正常页面只跑一次，不会为容错额外付出 OCR 时间。

纯逻辑：OCR 由调用方以回调注入（band_w -> lines），core 不依赖 OCR 引擎，
因此可以脱离图片与设备做单元测试。
"""

import numpy as np

from layout_profile import DEFAULT_LAYOUT
from quiz_parser import SLOT_LETTER_RE, extract_slots_from_band

MIN_SLOTS = 2
DEFAULT_SLOTS = 4      # 四选一；判断题只有 2 个，见 expected_slots


def letters_continuous(letters, minimum=MIN_SLOTS):
    """字母是否从 A 起连续（缺字母说明有选项没识别出来）。"""
    ordered = sorted(letters)
    if len(ordered) < minimum:
        return False
    return ordered == [chr(ord("A") + i) for i in range(len(ordered))]


def slots_complete(slots, minimum=MIN_SLOTS):
    """槽位是否从 A 起连续（缺字母说明该档把某个选项切丢了）。"""
    return letters_continuous([ch for ch, _ in slots], minimum)


def expected_slots(question_text, default=DEFAULT_SLOTS):
    """本题应有几个选项槽位：判断题 2 个（正确/错误），其余按四选一。

    只用来决定「要不要再跑一次竖带」，不参与选项组装。
    """
    return 2 if "判断题" in (question_text or "") else default


def options_complete(options, question_text, default=DEFAULT_SLOTS):
    """全屏解析出的选项是否已齐：数量达标且从 A 起连续。

    单看「连续」会放过被截断的 AB（A、B 本身就是连续的）：3.0b 金标里
    rapid 有 3 张就卡在此处提前返回，而竖带明明能读出 ABCD。所以数量
    必须按题型比，不能只看到两个就收。

    注意这只是下限：四选一页面凑满 4 个也可能还有第 5 个（见 needs_tail_probe）。
    """
    return (len(options) >= expected_slots(question_text, default)
            and letters_continuous(options))


def needs_tail_probe(question_text, default=DEFAULT_SLOTS):
    """凑满预期个数后要不要再探一次“末行下方”。

    判断题题库里恒为正确/错误两项，永远不会出现第三个选项，探它只是白花钱。
    """
    return expected_slots(question_text, default) > MIN_SLOTS


def row_gap(rows):
    """选项行距（相邻差值中位数）；不足两行或间距异常返回 None。"""
    rows = sorted(rows)
    if len(rows) < 2:
        return None
    gaps = sorted(b - a for a, b in zip(rows, rows[1:]))
    gap = gaps[len(gaps) // 2]
    return gap if gap > 0 else None


def next_slot_span(rows, frame_h):
    """末行下方“下一个槽位”的纵向区间 (top, bottom)，拿不到返回 None。

    从末行末尾半行开始取一行高：既避开末行本身（否则探针只会读到自己），
    又保证真的还有一行时能盖住它。
    """
    gap = row_gap(rows)
    if gap is None:
        return None
    # pos 来自解析层的浮点行中心，切片前统一取整
    top = int(sorted(rows)[-1] + gap // 2)
    if top >= frame_h:
        return None
    return top, int(min(frame_h, top + gap))


def prefer_new(old, new):
    """竖带重解出的 new 是否优于全屏解出的 old：先比数量，再比连续性。"""
    if len(new) != len(old):
        return len(new) > len(old)
    return not letters_continuous(old) and letters_continuous(new)


def probe_tail_slot(ocr, frame, frame_w, frame_h, options, layout=DEFAULT_LAYOUT):
    """末行下方还有没有全屏漏掉的槽位：只裁一行高的条带重认一次。

    数已识别的字母看不出“整行漏识”（3.0b 里 C 就是这么丢的），而无条件重跑
    整条竖带要 3~4s。折中是预测下一个槽位的位置、只认这一条。判据是“读到
    已有字母之外的字母”：末行被盖进条带时只会读到自己，不算误报。

    `ocr` 与 `pick_band_slots` 同签名（吃一张图，返回 OCR 行）。
    """
    span = next_slot_span([opt["pos"][1] for opt in options.values()], frame_h)
    if span is None:
        return False
    top, bottom = span
    band_w = band_widths(frame_w, layout)[0]
    known = set(options)
    for _box, text in ocr(np.ascontiguousarray(frame[top:bottom, :band_w])) or ():
        match = SLOT_LETTER_RE.match(text.strip())
        if match and match.group(1) not in known:
            return True
    return False


def band_widths(frame_w, layout=DEFAULT_LAYOUT):
    """各档竖带宽度（像素），去重且保持 layout 里的顺序。"""
    widths = []
    for ratio in layout.option_band_tries:
        width = max(1, int(frame_w * ratio))
        if width not in widths:
            widths.append(width)
    return widths


def pick_band_slots(ocr_band, frame_w, layout=DEFAULT_LAYOUT, known=None):
    """依次尝试各档带宽，返回 (槽位列表, 采用的宽度像素)。

    ocr_band(band_w) 返回该宽度下的 OCR 结果 [(box, text), ...]，失败返回
    None 或空列表。全部取不完整时返回槽位最多的那一档（可能为空）。

    known 是全屏已解析出的选项数，用来判断“换档还有没有意义”；None 表示
    调用方没给这个信息，按旧行为每次试满各档。

    长题只露出一个字母时（3.2 实测 1440x3200 的题：全屏 0 个、竖带三档都
    只有 A），换档只是把同一件事重做三遍，三档共 10.8s；而滚动后的下一帧
    会重新来过。known 为 0 且竖带也只读到 1 个槽位时收手，把这 8s 省下来。
    """
    widths = band_widths(frame_w, layout)
    best, best_w = [], widths[0]
    for width in widths:
        lines = ocr_band(width)
        slots = extract_slots_from_band(lines) if lines else []
        if not slots:
            continue
        if slots_complete(slots):
            return slots, width
        if len(slots) > len(best):
            best, best_w = slots, width
        if known == 0 and len(best) <= 1:
            break
    return best, best_w
