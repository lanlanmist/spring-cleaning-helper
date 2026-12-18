# -*- coding: utf-8 -*-
"""AI 回复 → 选项字母（V4 S6a）。

S6 之前这条规则藏在 `core/aibridge.py` 的 OCR 行扫描里：靠"题目气泡下方
第一条独立字母行"定位，整个判断依附于像素。内置浏览器直接把回复文本
取下来了，于是规则可以脱离 OCR 单独存在，也可以拿真实回复语料回归。

四层（由强到弱），任何一层拿不出**全部落在本题选项里**的字母就继续往下：

| 层 | 规则 | 例 |
|---|---|---|
| L1 | 显式答案，取最后一个匹配 | `正确答案：B` / `故选 A,C` |
| L2 | 整行（去标点后）只有字母，取最后一行 | `B` / `A、C` / `**B**` |
| L3 | 加粗标题 | 预处理已吃掉 `**`/`###`，落到 L1 或 L2 |
| L4 | 行内提及，且**恰好提到一个**字母 | `选项 B 是继承` |

两条硬规矩：

1. **绝不猜**。四层全失败返回 `None`，由上层换问法重发或跳过。随机点选
   会把正确率污染成噪声，比不答更糟。
2. L4 不实现文档里的裸 `B.` 形式。`B. 继承` 既可能是答案也可能只是
   复述选项，二者在文本上不可区分；而 `选项 B` / `选 B` 有引导词，能区分。
   L4 还要求全文只提到**一个**字母——提到 AB 两个说明它在比较，不是在作答。

判断题优先于字母规则（`正确的是` / `错误` 这类词先映射到选项文本），
字母规则只作兜底。
"""

import re

# 全角 ASCII（U+FF01..U+FF5E）→ 半角；全角空格单独处理
_WIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
_WIDTH[0x3000] = 0x20
# 零宽字符：从网页复制时经常夹带，会让"整行只有字母"判错
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)

_FENCE = re.compile(r"```.*?```|~~~.*?~~~", re.S)   # 代码块整段丢弃
_INLINE_CODE = re.compile(r"`([^`\n]*)`")          # 行内代码只留内容
_MARK = re.compile(r"[*#`_>]+")                     # markdown 装饰
_NBSP = "\u00a0"
# 去掉标点与空白后仍保留的字符：\w 在 Unicode 下包含中文，所以"答案是B"
# 不会被压成 "B"——只有真的只剩字母才进 L2
_PUNCT = re.compile(r"[^\w]|_", re.U)
# 选项上限按 A-H（现网 4 个，用户明说过以后可能 5 个）
_LETTERS_ONLY = re.compile(r"^[A-H]{1,8}$")
_LETTERS = re.compile(r"[^A-H]")

# L1：显式答案。长的写在前面只是可读性，finditer 取最后一个匹配才是关键。
# "是/为"要认：`正确答案是：B`、`最终答案为 D` 都是常见写法
_L1 = re.compile(
    r"(?:最终答案|正确答案|参考答案|答案|应选|故选|选择|正确选项)"
    r"\s*(?:是|为)?\s*[:：]?\s*([A-H](?:[、,，和/\s]*[A-H])*)")
# L4：行内提及。只要引导词，不要裸 "B."
_L4 = re.compile(r"(?:选项|选)\s*([A-H])")
# 选项列举的特征：字母后紧跟 .、，、）再接内容（`A. 封装`），说明在复述题干
_ENUMERATION = re.compile(r"[A-H][.、,，）)]\s*\S")
# 两个字母并列（`A 和 B` / `A、C`）：在比较而不是作答
_COMPARE = re.compile(r"[A-H]\s*(?:和|与|及|、|,|，|/)\s*[A-H]")

# 判断题：先判否定再判肯定——"不正确"里含"正确"。
# 选项文本与回复文本要分开判：选项是裸词（`A. 是`），回复里"是"太常见，
# 只能认"是的/是对的"这种明确措辞
_NEG_OPTION = re.compile(r"(不正确|不对|错误|错的|否|×|✗|false|wrong|\bno\b)")
_POS_OPTION = re.compile(r"(正确|对的|没错|是|√|✓|true|right|\byes\b)")
_NEG = re.compile(
    r"(不正确|不对|不是|并非|并不|错误|错的|否|×|✗|false|wrong|\bno\b)")
_POS = re.compile(r"(正确|对的|没错|是的|是对的|√|✓|true|right|\byes\b)")
# 题干/选项里出现这些才算"是判断题"，避免把普通单选题误当判断题
_JUDGE_OPTION = re.compile(
    r"(正确|错误|对|错|是|否|√|×|true|false|yes|no)", re.I)

# 题干里的多选提示。只作弱提示：判错方向（单选当多选点两个）代价很大，
# 所以宁可漏判让调用方显式传 multi
_MULTI_HINT = re.compile(
    r"(多选|多项选择|不定项|正确答案有|正确的有|说法正确的有|以下哪些|哪几项|包括哪些)")


def normalize(text):
    """统一成"方便用正则看"的形态：全角→半角、去零宽、去代码块与装饰、大写。

    代码块整段丢掉：AI 常在解析里贴一段代码，里面的 `A` / `B` 变量名
    会被"整行只有字母"误命中。
    """
    s = str(text or "")
    s = s.translate(_WIDTH)
    s = s.translate(_ZERO_WIDTH)
    s = s.replace(_NBSP, " ")
    s = _FENCE.sub(" ", s)
    s = _INLINE_CODE.sub(lambda m: m.group(1), s)
    s = _MARK.sub("", s)
    # 去掉装饰后常留下行首尾空格（`### 答案：B` → ` 答案：B`），按行修掉
    s = "\n".join(line.strip() for line in s.split("\n"))
    return s.upper()


def _option_texts(options):
    """把各种形状的选项统一成 `{字母: 文本}`。

    线上传进来的是 `{letter: {"pos":…, "text":…}}`，测试与工具里也见过
    `{letter: "文本"}`、`{letter: None}`、`["A", "B"]` 三种，一并认下——
    这个函数是"答案能不能落地"的唯一入口，形状不该由调用方背。
    """
    texts = {}
    if isinstance(options, dict):
        items = options.items()
    else:
        items = ((letter, None) for letter in (options or ()))
    for letter, info in items:
        key = str(letter).strip().upper()
        if not key:
            continue
        if isinstance(info, dict):
            texts[key] = str(info.get("text") or "")
        elif info is None:
            texts[key] = ""
        else:
            texts[key] = str(info)
    return texts


def is_judge(options):
    """选项里同时有"肯定项"和"否定项"才算判断题。

    只看选项文本，不看题干：题干在 Session 里可能被截断，选项反而稳定
    （`A. 正确` / `B. 错误`）。
    """
    texts = _option_texts(options)
    if len(texts) != 2:
        return False
    flags = [_JUDGE_OPTION.search(text) for text in texts.values()]
    if not all(flags):
        return False
    kinds = set()
    for text in texts.values():
        low = text.lower()
        kinds.add("neg" if _NEG_OPTION.search(low) else "pos")
    return kinds == {"neg", "pos"}


def looks_multi(question_text):
    """题干里有没有多选提示。判不准就返回 False（宁可按单选处理）。"""
    return bool(_MULTI_HINT.search(str(question_text or "")))


def _judge_answer(reply, texts):
    """判断题：把"正确/错误"映射到选项文本，返回字母或 None。"""
    negative = [k for k, text in texts.items()
                if _NEG_OPTION.search(text.lower())]
    positive = [k for k, text in texts.items()
                if k not in negative and _POS_OPTION.search(text.lower())]
    if not negative or not positive:
        return None
    low = reply.lower()
    if _NEG.search(low):
        return negative[0]
    if _POS.search(low):
        return positive[0]
    return None


def _scan_explicit(norm):
    """L1：取**最后一个**显式答案——多轮回复里后面的才是结论。"""
    found = None
    for match in _L1.finditer(norm):
        found = _LETTERS.sub("", match.group(1))
    return found


def _scan_lines(norm):
    """L2：去标点后整行只剩字母，取**最后一行**。"""
    found = None
    for line in norm.splitlines():
        compact = _PUNCT.sub("", line)
        if _LETTERS_ONLY.match(compact):
            found = compact
    return found


def _scan_mentions(norm):
    """L4：全文**恰好**提到一个字母，且不是在复述选项列表。

    "选项 A. 封装、B. 继承" 这类列举只出现一次引导词，光数提及会误判成
    只提到 A；所以先看有没有列举特征，有就整层放弃。
    """
    if _ENUMERATION.search(norm) or _COMPARE.search(norm):
        return None
    seen = []
    for match in _L4.finditer(norm):
        letter = match.group(1)
        if letter not in seen:
            seen.append(letter)
    return seen[0] if len(seen) == 1 else None


def _filtered(letters, valid):
    """只留下全落在本题选项里的答案；含越界字母整条作废。"""
    if not letters:
        return None
    if not set(letters) <= set(valid):
        return None
    return letters


def extract_answer(reply, options, multi=False, judge=None):
    """从 AI 回复里提纯出答案字母。

    reply   : AI 的整段回复（可含 markdown）
    options : 本题选项，见 `_option_texts` 支持的四种形状
    multi   : 多选则保留全部字母（去重排序），单选只取第一个
    judge   : 判断题；`None` 时按选项文本自动判断

    返回字母串（`"B"` / `"AC"`）或 `None`。**不猜**：拿不准就 None。
    """
    texts = _option_texts(options)
    if not texts:
        return None
    valid = list(texts)

    norm = normalize(reply)
    if not norm.strip():
        return None

    if judge is None:
        judge = is_judge(texts)

    if judge:
        hit = _judge_answer(norm, texts)
        if hit:
            return hit

    for scan in (_scan_explicit, _scan_lines, _scan_mentions):
        letters = _filtered(scan(norm), valid)
        if not letters:
            continue
        if not multi:
            return letters[0]
        return "".join(sorted(dict.fromkeys(letters)))

    return None
