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

from layout_profile import DEFAULT_LAYOUT
from quiz_parser import extract_slots_from_band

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
    """
    return (len(options) >= expected_slots(question_text, default)
            and letters_continuous(options))


def prefer_new(old, new):
    """竖带重解出的 new 是否优于全屏解出的 old：先比数量，再比连续性。"""
    if len(new) != len(old):
        return len(new) > len(old)
    return not letters_continuous(old) and letters_continuous(new)


def band_widths(frame_w, layout=DEFAULT_LAYOUT):
    """各档竖带宽度（像素），去重且保持 layout 里的顺序。"""
    widths = []
    for ratio in layout.option_band_tries:
        width = max(1, int(frame_w * ratio))
        if width not in widths:
            widths.append(width)
    return widths


def pick_band_slots(ocr_band, frame_w, layout=DEFAULT_LAYOUT):
    """依次尝试各档带宽，返回 (槽位列表, 采用的宽度像素)。

    ocr_band(band_w) 返回该宽度下的 OCR 结果 [(box, text), ...]，失败返回
    None 或空列表。全部取不完整时返回槽位最多的那一档（可能为空）。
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
    return best, best_w
