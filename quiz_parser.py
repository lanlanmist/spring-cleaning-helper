"""题目页面解析：从全屏 OCR 结果中提取题干与选项点击坐标。

核心策略（几何推断，应对水印干扰 / 选项内容含 ABCD 字母）：
1. 过滤水印/状态栏噪声行；
2. 按 y 坐标把文本框聚类为"视觉行"（字母与文字可能被拆成同行的多个框）；
3. 以"题目"标记行为锚点向下扩展得到题干；
4. 选项定位 = 几何特征而非文本前缀：
   - 选项前缀框（"A."/"B."）位于题型标签正下方同一竖带内；
   - 选项行纵向等间距（行距取众数），用已识别前缀行线性拟合出 A 的行位置；
   - 缺失前缀的选项行（如 A. 被水印污染）按拟合槽位回填；
   - 其余内容行（含选项文本里出现的 A/B/C/D 字母）就近归属，不当作选项；
5. 选项点击坐标取 (屏幕宽/2, 行中心y)，选项卡片横向铺满，命中稳定。
"""

import re

from layout_profile import DEFAULT_LAYOUT

# 选项字母竖带（宽度见 DEFAULT_LAYOUT.option_band_ratio）：选项字母列横向
# 固定在屏幕左侧（约占宽度 20%），纵向随题目/选项长度延伸。单独裁出这一
# 条竖带做 OCR，得到的 A/B/C… 序列比全屏识别更稳（长题时尤为明显）。
# 竖带内只取“纯字母”框（"A" / "A." / "A:"），选项正文另行归属
# 分隔符兼容半角 . :、全角。．：：五种写法（OCR 常混用）
SLOT_LETTER_RE = re.compile(r'^\s*([A-H])\s*[.。．:：]?\s*$')
# 宽松前缀：行首 "A." 后可能跟选项内容（前缀与内容同框）；
# OCR 常把 "." 误识为 ":" 或全角符号，一并容忍
OPTION_PREFIX_RE = re.compile(r'^\s*([A-H])\s*[.。．:：]')
# 严格前缀：整个框只是 "A."（前缀与内容分框）
OPTION_PREFIX_STRICT_RE = re.compile(r'^\s*([A-H])\s*[.。．:：]\s*$')
# 选项字母上限：题库目前四选一，代码按用户要求“做一点宽容”预留到 H
MAX_OPTION_LETTERS = 8
# 水印特征：完整日期 2026-08-04、残缺日期片段 08-04 21:29、整行纯长数字串
# （水印里 “8033 57385” 这种）。注意长数字不能按“含 5 位数”判——选项正文里
# 常出现 11000、10500 这类值；2026-11-27 真机那道 SQL 题四个选项因此全被丢掉，
# 只剩一个 “00”，豆包只能答“题目不完整”。
WATERMARK_RE = re.compile(
    r'(20\d{2}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}'
    r'|^\s*\d{5,}(?:\s+\d{5,})*\s*$'
    r'|^\s*\d{1,2}\s*[-./]\s*\d{1,2}\s+\d{1,2}[:：]\d{2})')


QUESTION_MARKER = "题目"
HINT_WORD = "查看提示"
TYPE_WORDS = ("单选题", "多选题", "选择题", "判断题")
# 选项文本开头混入的水印数字片段（如 "D.22将循环..." 中的 22、"A:8- ..."）
OPTION_LEAD_DIGITS_RE = re.compile(
    r'^(?:\d{1,4}|[A-H])[:：]?\s*\d{0,2}\s*[-./]\s*')
# 行首噪声符号：点号之外，OCR 还会把竖带字母旁的中点/圆点/引号混进
# 选项正文（真机 1125："·B：显示当前操作系统的名称"、'". D:RHEL'）。
# "-" 故意不收：选项正文常以 "-rwxr-xr-x"、"-l" 这类短横开头。
OPTION_NOISE = ".。．:：·•・\"'“”‘’"
LEAD_NOISE_CHARS = '[' + re.escape(OPTION_NOISE) + ']'
# 与前缀粘连的孤立点号（". D:free -m" 里的点 + 空格）
LEAD_JUNK_SPACE_RE = re.compile(r'^\s*' + LEAD_NOISE_CHARS + r'+\s+')
# 噪声符号紧贴下一个字母前缀（"．D：所有人都可访问"、"·B：…"）
LEAD_JUNK_PREFIX_RE = re.compile(
    r'^\s*' + LEAD_NOISE_CHARS + r'+(?=[A-H]\s*[.。．:：])')
# 字母框被 OCR 读成标点后留下的行首残段：q003 的 "：正确"、q002 的
# "，要求用户单独查看SDK隐私政策"。只收全角标点——ASCII 的 "." 与 "-"
# 可能是正文（".NET 框架"、"-rwxr-xr-x"），不能无条件削。
LEAD_PUNCT_RESIDUE_RE = re.compile(r'^\s*[，、；：。．！？…·•・》」』］】）]+')
# 行首 ASCII 点残渣：真机 1125 第六轮 q003 的判断题选项读成 ".正确"（字母框残影）。
# 只削“点后面紧跟中文”的情况——".NET 框架" 这类正文点后是英文，不能用。
LEAD_DOT_CJK_RE = re.compile(r'^\s*[.．]+\s*(?=[\u4e00-\u9fa5])')
# 代码块语言标签（"sql"/"python" 等独立成框）与"复制"按钮
CODE_LANG_TAGS = ("sql", "python", "java", "javascript", "c++", "shell", "go")
CODE_COPY_WORD = "复制"
# 行首行号（代码块 "1 SELECT ..." 中的 1）
LINE_NO_RE = re.compile(r'^\s*\d{1,3}\s+(?=\S)')


def is_noise(text):
    """判断一行文本是否为水印/状态栏噪声。

    注意：纯数字/符号行不再整体过滤——选项可能是 "25, 0" 这类
    纯数字内容；水印主体已在 OCR 前做颜色抹除，这里只拦日期模式。
    """
    t = text.strip()
    if not t:
        return True
    if WATERMARK_RE.search(t):
        return True
    return False


def group_rows(ocr_lines, gap_threshold, band_right=0.0):
    """把 [(box, text), ...] 按 y 中心聚类为视觉行。

    返回 [{'y','bottom','x0','x1','text'}, ...]，按 y 升序。
    行内多个框按 x 排序合并（如 "B." 与 "错误" 合并为 "B. 错误"）。
    位于选项前缀竖带（x0 <= band_right）内的框独立成行，
    避免水印/前缀与同行内容框误合并。
    """
    items = []
    for box, text in ocr_lines:
        cy = (box[0][1] + box[2][1]) / 2
        bottom = max(p[1] for p in box)
        x0 = min(p[0] for p in box)
        x1 = max(p[0] for p in box)
        # band 标记位：True 表示该框属于前缀竖带，聚类时不与内容框合并
        items.append((cy, bottom, x0, x1, text.strip(),
                      band_right > 0 and x0 <= band_right))
    items.sort(key=lambda t: t[0])

    rows = []
    for cy, bottom, x0, x1, text, in_band in items:
        last = rows[-1] if rows else None
        mergeable = (last is not None and abs(cy - last["y"]) <= gap_threshold
                     and last["_band"] == in_band)
        if mergeable:
            row = last
            n = len(row["_parts"])
            row["y"] = (row["y"] * n + cy) / (n + 1)
            row["bottom"] = max(row["bottom"], bottom)
            row["x0"] = min(row["x0"], x0)
            row["x1"] = max(row["x1"], x1)
            row["_parts"].append((x0, text))
        else:
            rows.append({"y": cy, "bottom": bottom, "x0": x0, "x1": x1,
                         "_band": in_band, "_parts": [(x0, text)]})
    for row in rows:
        parts = sorted(row.pop("_parts"), key=lambda p: p[0])
        row["text"] = " ".join(t for _, t in parts)
    return rows


def _clean_option_text(text):
    """去掉选项前缀残留与开头混入的水印数字。

    题库自带的选项正文常常也带字母前缀（"A:df -h"），OCR 又把左侧字母
    框与正文读成一框（"D.. D:free -m"），所以前缀要反复剥：先按完整
    前缀剥，再削掉夹在中间的孤立点号，直到不再变化。
    """
    text = text.strip()
    for _ in range(3):
        stripped = OPTION_PREFIX_RE.sub("", text, count=1).strip()
        if stripped == text:
            break
        text = stripped
    text = LEAD_JUNK_SPACE_RE.sub("", text)
    text = LEAD_JUNK_PREFIX_RE.sub("", text)
    text = OPTION_PREFIX_RE.sub("", text, count=1).strip()
    text = LEAD_PUNCT_RESIDUE_RE.sub("", text).strip()
    text = LEAD_DOT_CJK_RE.sub("", text).strip()
    return OPTION_LEAD_DIGITS_RE.sub("", text)


def _append_text(text, frag):
    """把折行/拆框的片段拼到选项正文后面，同一段字不重复拼。

    真机 1125 q002 的 "B.集"：字母框与正文首字连成一框，正文行本身又被
    单独识别出来，于是 "集" 以残段形式再来一遍，选项成了
    "集中展示SDK名称和处理规则 集"。

    短片段的重复只认首尾：真机 2026-11-27 的 SQL 题 A 选项折成
    "...9500,120" + "00"，"00" 夹在 "9000"、"120" 中间，按“出现在
    别处就算重复”会把折行的尾数整段丢掉——宁可多拼一次。接缝两边
    都是数字时不空格（"120" + "00" → "12000"）。
    """
    frag = (frag or "").strip()
    if not frag:
        return text
    if not text:
        return frag
    if len(frag) <= 3 and (text.startswith(frag) or text.endswith(frag)):
        return text
    sep = "" if (text[-1].isdigit() and frag[0].isdigit()) else " "
    return (text + sep + frag).strip()


def _fill_orphans(options, q_rows, max_dy):
    """把题干区里“丢了字母框”的选项行补回空选项。

    真机 q003：A 行的字母框没被识别，剩下的 "A:df -h" 落进了题干区
    （选项区起点从 B 算起），选项 A 于是为空，AI 只能瞎猜。题干区里以
    "X:" 开头、且纵向正对着该槽位的行，本质就是那一行选项，直接认领。
    """
    for letter, info in options.items():
        if info["text"]:
            continue
        best, best_dy = None, None
        for r in q_rows:
            m = OPTION_PREFIX_RE.match(r["text"].strip())
            if not m or m.group(1) != letter:
                continue
            dy = abs(r["y"] - info["pos"][1])
            if dy > max_dy or (best_dy is not None and dy >= best_dy):
                continue
            best, best_dy = r, dy
        if best is not None:
            info["text"] = _clean_option_text(best["text"])
    return options


def _merge_visual_lines(rows, threshold):
    """把行按 y 再次聚类为视觉行，行内按 x 排序（代码块多列框保序）。"""
    merged = []
    for r in sorted(rows, key=lambda r: r["y"]):
        if merged and abs(r["y"] - merged[-1][0]["y"]) <= threshold:
            merged[-1].append(r)
        else:
            merged.append([r])
    return [" ".join(r["text"] for r in sorted(part, key=lambda r: r["x0"]))
            for part in merged]


def _clean_qline(text):
    """清洗题目区的一行文本；应整体丢弃时返回 None。"""
    t = text.strip()
    if not t:
        return None
    # 代码块 UI：语言标签、复制按钮（可能同行出现）
    tokens = [tk.strip("。， ") for tk in t.split()]
    if all(tk.lower() in CODE_LANG_TAGS or tk == CODE_COPY_WORD
           for tk in tokens if tk):
        return None
    # 孤立行号（代码块左侧的 1/2/3）
    if re.fullmatch(r'\d{1,3}', t):
        return None
    # 行首行号（"1 SELECT ..."）与"题目"标记
    t = LINE_NO_RE.sub("", t)
    t = re.sub(r'[【\[（(]?\s*题目\s*[:：]?\s*[】\]）)］〗」]?', '', t)
    t = t.replace(HINT_WORD, "").strip()
    return t or None


# 被屏幕右缘切断的代码行，行尾常挂在这些“还没写完”的符号上：真机 q005 的
# `static void clear() { System.out.` 就断在点号。“;”与“,”不在此列——以
# 分号结尾的代码行通常是写完了的（"cache.clear();"），列进来只会误报。
CODE_OPEN_TAIL_CHARS = ".,=+-*/<>|&(（[［{【"
# 成对符号：截断会让其中一边落进屏幕外面
CODE_PAIRS = (("(", ")"), ("（", "）"), ("[", "]"),
              ("［", "］"), ("{", "}"), ("【", "】"))


def _ascii_ratio(text):
    """文本里 ASCII 字符的占比；中文自动换行行很低，代码行接近 1。"""
    return sum(1 for ch in text if ord(ch) < 128) / len(text) if text else 0.0


def _tail_open(text):
    """行尾是不是“话没说完”：挂在开放符号上，或括号/引号没配对。"""
    t = text.rstrip()
    if not t:
        return False
    if t[-1] in CODE_OPEN_TAIL_CHARS:
        return True
    if any(t.count(a) != t.count(b) for a, b in CODE_PAIRS):
        return True
    return t.count('"') % 2 == 1 or t.count("'") % 2 == 1


def edge_cut_lines(ocr_lines, frame_w, frame_h, layout=DEFAULT_LAYOUT):
    """疑似被屏幕右缘切断的代码行（文本按 y 升序）。

    代码块不自动换行，超出屏幕右缘的部分会被裁掉，行尾于是挂在开放符号上
    （`System.out.`），或括号没配对（`main(String[]`）。中文题干自动换行后
    右边界同样贴着页边（实测 0.89~0.93 屏宽），所以必须再要一个 ASCII 占比
    条件把它们排除——代码行是 1.00，中文行 ≤0.67。

    返回的文本与 `question_text` 里的行串同源（同一套视觉行重排 + 清洗），
    调用方可以直接做子串定位。
    """
    clean = [(box, t) for box, t in ocr_lines if not is_noise(t)]
    band_right = frame_w * layout.option_band_ratio
    rows = group_rows(clean, frame_h * layout.row_tol_ratio, band_right)
    if not rows:
        return []
    tol = frame_h * layout.merge_tol_ratio
    groups, cur = [], []
    for r in sorted(rows, key=lambda r: r["y"]):
        # 与簇首行比、不是与簇内末行比——与 _merge_visual_lines 完全一致，
        # 否则行距密集的代码块会聚类不同，拼出的行串就位不到题干里
        if cur and abs(r["y"] - cur[0]["y"]) > tol:
            groups.append(cur)
            cur = []
        cur.append(r)
    if cur:
        groups.append(cur)

    hints = []
    for group in groups:
        text = _clean_qline(" ".join(r["text"] for r in
                                     sorted(group, key=lambda r: r["x0"])))
        if not text:
            continue
        if max(r["x1"] for r in group) < frame_w * layout.code_edge_ratio:
            continue
        if _ascii_ratio(text) < layout.code_ascii_ratio:
            continue
        if _tail_open(text):
            hints.append(text)
    return hints


def _is_option_like(r, band_right):
    """竖带内且形如 "X." 前缀的行（选项起点）。"""
    text = r["text"].strip()
    return (r["x0"] <= band_right
            and re.match(r'^\s*[A-H]\s*[.。．:：]', text) is not None)


def _sequential_options(zone, frame_w):
    """兜底：无任何前缀框时，按视觉行顺序依次赋 A/B/C...。"""
    options = {}
    last_idx = -1
    for seq, r in enumerate(zone):
        m = OPTION_PREFIX_RE.match(r["text"])
        if m:
            idx = ord(m.group(1)) - ord("A")
        elif last_idx + 1 < len(zone):
            idx = last_idx + 1
        else:
            idx = seq
        letter = chr(ord("A") + idx)
        last_idx = max(last_idx, idx)
        if letter not in options:
            options[letter] = {"text": _clean_option_text(r["text"]),
                               "pos": (frame_w / 2, r["y"])}
    return options


def extract_slots_from_band(band_lines):
    """从左侧字母竖带的 OCR 结果提取选项槽位。

    band_lines 是“只裁了左侧 DEFAULT_LAYOUT.option_band_ratio 宽度”的
    图像的识别结果，
    裁剪只发生在横向，因此 y 坐标与原图一致，可直接用作点击行。
    返回 [(字母, 行中心 y), ...]，按 y 升序；同一字母重复出现时取最靠上
    的一个（竖带内真正的槽位总是在该字母所在行的顶部）。
    """
    found = {}
    for box, text in band_lines:
        m = SLOT_LETTER_RE.match(text.strip())
        if not m:
            continue
        cy = (box[0][1] + box[2][1]) / 2
        letter = m.group(1)
        if letter not in found or cy < found[letter]:
            found[letter] = cy
    return sorted(found.items(), key=lambda kv: kv[1])


def _extend_tail_options(options, zone, frame_w, frame_h, used=None,
                         layout=DEFAULT_LAYOUT):
    """末位选项的字母框丢了、正文却还带着 "E:" 前缀时，按前缀补出槽位。

    全屏只认到 ABCD、竖带也没读出 E 时，E 行会躺在内容列里：就近归属要么
    把它并到 D 上、要么按行距直接丢掉，AI 于是少一个选项（与 1125 第五轮
    Q5 丢 C 属同一类问题，只是发生在末尾）。只认“紧跟在末行下方、带下一个
    字母前缀”的行，宁可漏补也不误吞正文；补满 MAX_OPTION_LETTERS 即停。

    used 传入时，补出来的行会登记进去，后续“内容行就近归属”不再重复拼。
    """
    if not options:
        return options
    rows = sorted(zone, key=lambda r: r["y"])
    last_letter = max(options)
    limit = chr(ord("A") + MAX_OPTION_LETTERS - 1)
    while last_letter < limit:
        ys = [info["pos"][1] for info in options.values()]
        gaps = sorted(b - a for a, b in zip(ys, ys[1:]))
        gap = (gaps[len(gaps) // 2] if gaps
               else frame_h * layout.default_row_gap_ratio)
        need = chr(ord(last_letter) + 1)
        last_y = options[last_letter]["pos"][1]
        cands = []
        for r in rows:
            if used is not None and id(r) in used:
                continue
            m = OPTION_PREFIX_RE.match(r["text"].strip())
            if not m or m.group(1) != need:
                continue
            if not last_y + gap * 0.3 <= r["y"] <= last_y + gap * 2.5:
                continue
            body = _clean_option_text(r["text"])
            if len(body) >= 4 and body in options[last_letter]["text"]:
                continue      # 这行已经被并进末位选项，不能再造一个槽位
            cands.append(r)
        if not cands:
            break
        row = min(cands, key=lambda r: abs(r["y"] - (last_y + gap)))
        options[need] = {"text": _clean_option_text(row["text"]),
                         "pos": (frame_w / 2, row["y"])}
        if used is not None:
            used.add(id(row))
        last_letter = need
    return options


def _attribute_rows(anchors, rows, row_gap, layout=DEFAULT_LAYOUT):
    """把正文行归属到选项，返回 {字母: 拼好的文本}。

    anchors: [(字母, y)] 选项行的 y 锚点；
    rows: 待归属的正文行（调用方已按来源筛过、尚未归属的）。
    两条路径（竖带槽位、前缀拟合）共用这一份归属规则：真机 2026-11-27
    的 SQL 题，A 的正文被折成 "...9500,120" 与 "00" 两行，第二次
    修复只改了槽位路径，实际生效的却是前缀路径——两处各写一遍就会
    差半拍。按 y 排序后再归属，折行的片段才按阅读顺序拼。

    归属按**区间**算，不看“谁离我最近”：同一天整组回归的第 2 题，C 折成
    4 行，第 4 行（"gs;"）距 C 的锚点 120px、距下一项 D 的锚点只有 60px，
    “最近”规则把它塞到了 D 前面（导出成 "D. gs; D:SELECT …"）；第 3 题
    的 D 也折成 4 行，第 4 行（"department"）超出 0.6 倍行距被直接丢掉。
    选项是自上而下的块，锚点到下一个锚点之间就是它的地盘；只有最后
    一项没有下一锚点截断，另用一整倍行距挡住页脚。
    """
    texts = {letter: "" for letter, _ in anchors}
    if not anchors or not rows:
        return texts
    ordered = sorted(anchors, key=lambda a: a[1])
    tolerance = row_gap * 0.25          # 正文行比锚点略高也算本项（同一行）
    last_letter = ordered[-1][0]
    for r in sorted(rows, key=lambda row: row["y"]):
        y = r["y"]
        picked = None
        for letter, anchor_y in ordered:
            if y + tolerance < anchor_y:
                break
            picked = (letter, anchor_y)
        if picked is None:
            # 比第一个锚点还高：只有贴得够近才收（整行被 OCR 抬高的情形）
            nearest = min(ordered, key=lambda a: abs(a[1] - y))
            if abs(nearest[1] - y) > row_gap * layout.row_gap_match_ratio:
                continue
            picked = nearest
        elif picked[0] == last_letter and y - picked[1] > row_gap:
            continue
        texts[picked[0]] = _append_text(texts[picked[0]], r["text"])
    return texts


def _options_from_slots(slot_hint, content_rows, band_extra, frame_w, frame_h,
                        layout=DEFAULT_LAYOUT):
    """按竖带槽位组装选项：槽位给字母与点击 y，文本就近归属。

    竖带宽度内的行多数是字母/水印残留，只有宽度足够大的行（选项正文因
    排版紧贴左侧）才作为文本候选，否则会把 "A." 当成选项内容。
    带 _force 标记的行是从竖带前缀框里截出的正文残段（如 "A. 财产损失"
    被 OCR 识别成一整框），宽度不可信但文本必须保留。
    """
    ys = [y for _, y in slot_hint]
    gaps = [b - a for a, b in zip(ys, ys[1:])]
    row_gap = (sorted(gaps)[len(gaps) // 2] if gaps
               else frame_h * layout.default_row_gap_ratio)
    extra_rows = [r for r in band_extra
                  if r.get("_force")
                  or (r["x1"] - r["x0"]) > frame_w * layout.band_wide_ratio]
    texts = _attribute_rows(slot_hint, content_rows + extra_rows,
                            row_gap, layout)
    return {letter: {"text": _clean_option_text(texts.get(letter, "")),
                     "pos": (frame_w / 2, y)}
            for letter, y in slot_hint}


def _strip_option_tail(question_text, options):
    """削掉题干末尾重复的选项行。

    真机 q017：A 的字母框没识别，整行 "A:存放用户主目录" 落进题干区，
    随后被 _fill_orphans 认领回选项——题干与选项就各有一份，导出的题面
    也会带着这个尾巴。只削带字母前缀的末尾行（如 "A:xxx"），宁可漏削
    也不误伤正常题干；削完不足原长一半则放弃。
    """
    text = question_text or ""
    for info in options.values():
        body = info["text"].strip()
        if len(body) < 2:
            continue
        m = re.search(r'\s*[A-H]\s*[.。．:：]\s*' + re.escape(body) + r'\s*$',
                      text)
        if m and m.start() >= len(text) * 0.5:
            text = text[:m.start()].rstrip()
    return text


def parse_question_page(ocr_lines, frame_w, frame_h, slot_hint=None,
                        layout=DEFAULT_LAYOUT):
    """解析答题页（对外入口）：切出题干与选项后清一次题干尾巴。

    参数与返回值同 _parse_question_page_body。
    """
    question_text, options = _parse_question_page_body(
        ocr_lines, frame_w, frame_h, slot_hint, layout)
    return _strip_option_tail(question_text, options), options


def _parse_question_page_body(ocr_lines, frame_w, frame_h, slot_hint=None,
                              layout=DEFAULT_LAYOUT):
    """解析答题页。

    slot_hint: 左侧字母竖带直读出的槽位 [(字母, y), ...]。提供时跳过
    “前缀行拟合 + 缺失回填”，直接按槽位归属选项文本——长题或全屏
    OCR 漏识字母时由调用方补上，比拟合推断更可靠。
    layout: 布局比例（见 layout_profile），默认全局 DEFAULT_LAYOUT。

    返回 (question_text, options)：
      question_text: 题干文本（含题型标签），失败为 None；
      options: {字母: {"text": 选项文本, "pos": (点击x, 点击y)}}。
    """
    clean = [(box, t) for box, t in ocr_lines if not is_noise(t)]
    # 选项前缀竖带：屏幕左侧一段固定宽度（选项字母排在题型标签正下方）
    band_right = frame_w * layout.option_band_ratio
    rows = group_rows(clean, frame_h * layout.row_tol_ratio, band_right)
    if not rows:
        return None, {}

    # 题型标签（题目锚点上方的"单选题/多选题/判断题"）
    type_label = ""
    q_idx = next((i for i, r in enumerate(rows) if QUESTION_MARKER in r["text"]),
                 None)
    if q_idx is None:
        # 无"题目"标记时，取第一个足够长的行作题干起点
        q_idx = next((i for i, r in enumerate(rows)
                      if len(r["text"]) >= 8
                      and r["y"] > frame_h * layout.question_zone_start_ratio),
                     None)
    if q_idx is None:
        return None, {}
    for r in rows[:q_idx]:
        hit = next((w for w in TYPE_WORDS if w in r["text"]), None)
        if hit:
            type_label = hit
            break

    # --- 题目区边界：首个选项前缀行（竖带内 "X." 行）或"查看提示" ---
    hint_idx = next((i for i, r in enumerate(rows) if HINT_WORD in r["text"]),
                    len(rows))
    opt_start = next((i for i in range(q_idx + 1, hint_idx)
                      if _is_option_like(rows[i], band_right)), None)

    if opt_start is not None:
        # 与首个前缀行同一视觉行的内容框（如判断题的"正确"）在 rows 里
        # 可能因 y 坐标抖动排在前缀行之前——按 y 边界一并划入选项区，
        # 否则会误并入题干导致选项 A 为空
        y_bound = rows[opt_start]["y"] - frame_h * layout.merge_tol_ratio
        q_area_end = next((i for i in range(q_idx + 1, opt_start + 1)
                           if rows[i]["y"] >= y_bound), opt_start)
    else:
        # 兜底（无 "X." 前缀的页面，如纯判断题）：按行距扩展题干
        q_end = q_idx
        i = q_idx + 1
        while i < hint_idx:
            nxt = rows[i]
            gap = nxt["y"] - rows[q_end]["y"]
            if gap >= frame_h * layout.question_extend_gap_ratio \
                    or HINT_WORD in nxt["text"]:
                break
            narrow_band = ((nxt["x1"] - nxt["x0"])
                           < frame_w * layout.band_narrow_ratio)
            if nxt.get("_band") and narrow_band:
                i += 1
                continue  # 竖带内窄框（残留噪声）：跳过不并入题干
            q_end = i
            i += 1
        q_area_end = q_end + 1

    # 题目区文本：视觉行重排（代码块多列框按 x 排序）后逐行清洗
    question_lines = []
    for text in _merge_visual_lines(rows[q_idx:q_area_end],
                                    frame_h * layout.merge_tol_ratio):
        t = _clean_qline(text)
        if t:
            question_lines.append(t)
    question_text = " ".join(question_lines).strip()
    if type_label:
        question_text = f"[{type_label}] {question_text}"

    # --- 选项区：题目区边界 ~ "查看提示" ---
    if hint_idx < len(rows):
        zone = rows[q_area_end:hint_idx]
    else:
        # 无“查看提示”时只能按屏高截断，防页脚按钮混进选项；但长题会把
        # 选项整体挤到屏底（真机 q004 是代码填空题，A/B/C 正文落在屏高
        # 81%~99%），这一刀会把 zone 切成空、三个选项文本全空。竖带槽位
        # 是“选项确实在这里”的直接证据，有它就以后一个槽位为准放宽。
        limit = frame_h * layout.option_zone_end_ratio
        if slot_hint:
            limit = max(limit, slot_hint[-1][1]
                        + frame_h * layout.row_tol_ratio)
        zone = [r for r in rows[q_area_end:] if r["y"] < limit]
        if not zone and slot_hint:
            zone = rows[q_area_end:]
    if not zone:
        if slot_hint:
            return question_text, _options_from_slots(slot_hint, [], [],
                                                      frame_w, frame_h,
                                                      layout)
        return question_text, {}

    # --- 按几何列分类：选项前缀竖带 vs 内容列 ---
    prefix_rows = []   # {'row','letter','rest'}：带 "X." 前缀的选项行
    band_extra = []    # 竖带内非前缀行（水印/缺失前缀的选项行，仅作槽位候选）
    content_rows = []  # 选项内容行（含选项文本里拆出的孤立字母）
    for r in zone:
        text = r["text"].strip()
        if r["x0"] <= band_right:
            m_strict = OPTION_PREFIX_STRICT_RE.match(text)
            m_loose = OPTION_PREFIX_RE.match(text)
            if m_strict:
                prefix_rows.append({"row": r, "letter": m_strict.group(1),
                                    "rest": ""})
                continue
            if m_loose:
                prefix_rows.append({"row": r, "letter": m_loose.group(1),
                                    "rest": text[m_loose.end():].strip()})
                continue
            band_extra.append(r)
            continue
        content_rows.append(r)

    if slot_hint:
        # 竖带直读槽位：字母与行位置均可信，不再拟合/回填；
        # 前缀框里截出的正文残段一并作为文本候选，避免选项文本丢失
        extra = list(band_extra)
        for p in prefix_rows:
            if p["rest"]:
                extra.append(dict(p["row"], text=p["rest"], _force=True))
        options = _options_from_slots(slot_hint, content_rows, extra,
                                      frame_w, frame_h, layout)
        # 竖带也没读出末位字母时，正文里的 "E:" 前缀是最后一根线索
        _extend_tail_options(options, zone, frame_w, frame_h, layout=layout)
        return question_text, _fill_orphans(
            options, rows[q_idx:q_area_end],
            frame_h * layout.default_row_gap_ratio * layout.slot_search_ratio)

    if not prefix_rows:
        # 完全无前缀（如纯判断题）：按顺序兜底分配
        return question_text, _sequential_options(zone, frame_w)

    # --- 行距估计：前缀行足够多时最小二乘拟合（抗漏识前缀造成的
    #     大间隔），否则取间隔众数（选项纵向等间距） ---
    ys_pairs = sorted((ord(p["letter"]) - ord("A"), p["row"]["y"])
                      for p in prefix_rows)
    # 两点也要拟合：只认到 A 与 D 两个前缀时（q001 的 B/C 字母框全丢），
    # 直接拿 y 差当行距会放大三倍，后续槽位位置全错。
    if len(ys_pairs) >= 2:
        n = len(ys_pairs)
        mx = sum(x for x, _ in ys_pairs) / n
        my = sum(y for _, y in ys_pairs) / n
        den = sum((x - mx) ** 2 for x, _ in ys_pairs)
        row_gap = (sum((x - mx) * (y - my) for x, y in ys_pairs) / den
                   if den else frame_h * layout.default_row_gap_ratio)
    else:
        ysv = [y for _, y in ys_pairs]
        gaps = [b - a for a, b in zip(ysv, ysv[1:])]
        if gaps:
            median = sorted(gaps)[len(gaps) // 2]
            keep = [g for g in gaps
                    if g >= median * layout.gap_median_keep_ratio] or gaps
            row_gap = sum(keep) / len(keep)
        else:
            row_gap = frame_h * layout.default_row_gap_ratio

    # --- 线性拟合出字母 A 的行位置，槽位数以最大前缀字母为准 ---
    origins = [p["row"]["y"] - (ord(p["letter"]) - ord("A")) * row_gap
               for p in prefix_rows]
    y_origin = sum(origins) / len(origins)
    n_slots = min(MAX_OPTION_LETTERS,
                  max(ord(p["letter"]) - ord("A") + 1 for p in prefix_rows))

    letter_rows = []   # [letter, y, 初始文本]
    used = set()
    for p in sorted(prefix_rows, key=lambda p: p["row"]["y"]):
        letter_rows.append([p["letter"], p["row"]["y"], p["rest"]])
        used.add(id(p["row"]))

    # 缺失字母按槽位回填：优先取槽位附近的宽内容行作为该选项行
    pool = [r for r in content_rows + band_extra if id(r) not in used]
    for k in range(n_slots):
        letter = chr(ord("A") + k)
        if any(lr[0] == letter for lr in letter_rows):
            continue
        ey = y_origin + k * row_gap
        if not (0 <= ey <= frame_h):
            continue
        cands = [r for r in pool
                 if abs(r["y"] - ey) <= row_gap * layout.slot_search_ratio]
        if cands:
            # 宽内容行优先（窄框多为水印残留），同级再按距离
            cands.sort(key=lambda r: (0 if (r["x1"] - r["x0"])
                                      > frame_w * layout.band_wide_ratio
                                      else 1, abs(r["y"] - ey)))
            r = cands[0]
            # 竖带内的窄框（字母残影/点）仅借用其 y 定位，文本不带入；但正文
            # 列里的窄框是真短选项——真机 1125 第五轮 q005 的 C 字母框全丢，
            # 正文 "退休返聘人员" 只有 295px，比 0.3 × 屏宽（324px）少 29px
            # 就被当成水印丢了，选项文本成了（未识别到文本）
            wide = ((r["x1"] - r["x0"]) > frame_w * layout.band_wide_ratio
                    or r["x0"] > band_right)
            keep_text = wide or OPTION_PREFIX_RE.match(r["text"].strip())
            letter_rows.append([letter, r["y"], r["text"] if keep_text else ""])
            used.add(id(r))
        else:
            letter_rows.append([letter, ey, ""])
    letter_rows.sort(key=lambda t: t[1])

    options = {lr[0]: {"text": lr[2], "pos": (frame_w / 2, lr[1])}
               for lr in letter_rows}

    # 末位选项字母框丢失（E 只以 "E:xxx" 落在内容列）：先按前缀补槽位，
    # 免得下面把它并到 D 的正文里
    _extend_tail_options(options, [r for r in content_rows + band_extra
                                   if id(r) not in used],
                         frame_w, frame_h, used, layout)

    # --- 内容行就近归属（选项内容折行/拆框都归到最近的选项行） ---
    # 锚点用 options 里的 pos：_extend_tail_options 刚补进来的末位选项
    # 只在 options 里，letter_rows 还没有它。
    texts = _attribute_rows(
        sorted((letter, info["pos"][1]) for letter, info in options.items()),
        [r for r in content_rows if id(r) not in used],
        row_gap, layout)
    for letter, info in options.items():
        info["text"] = _append_text(info["text"], texts.get(letter, ""))

    # 字母框丢失、整行被划进题干（真机 q003 的 A）：按槽位认领回来
    _fill_orphans(options, rows[q_idx:q_area_end],
                  row_gap * layout.slot_search_ratio)

    for info in options.values():
        info["text"] = _clean_option_text(info["text"])

    return question_text, options
