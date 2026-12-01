# -*- coding: utf-8 -*-
"""超能模式（V4 S7）：从桌面走到答题页的那段路。

答题本身仍由 `core.session.Session` 负责；本模块只管三件“看屏 → 结论”的事：

- `find_text()`：要点的词在这一屏的哪儿（词语点击链的一步）；
- `dashboard_rows()` / `pick_pending()`：仪表盘有几行、每行做完没、哪行还没做完、
  「前往答题」按钮在哪儿（两级下钻就是对着“同名行”再 `dashboard_rows` 一次）；
- `dhash()` / `distance()`：**页面稳定了吗**——点完一步要等画面不动再截图，
  否则拿到的是过渡帧（实机上是白屏或半截列表）。

全部是纯函数：只吃 `[(box, text), ...]`（`core.ocr.base.text_lines` 的形状）与
帧尺寸/灰度图，不碰 adb、不碰 Session、不打日志。这样“链走得对不对”能在
离线夹具上钉死，真机只负责验坐标。

几处取舍都来自实机排版：

- **匹配优先级：完全相等 > 前缀 > 包含**，同级取最靠上（再靠左）。仪表盘上
  「我的任务」与「我的任务(3)」并存时，前者才是标题栏；反过来把「我的任务」
  命中到带进度的行上，下钻就会进错层。
- **聚行用中心点 y 的邻近判定**（`SAME_ROW_Y`），不用绝对等高：同一行里
  左标题与右侧按钮字号不同，框高差 20px 很常见。
- **进度正则同时吃半角与全角斜杠**：OCR 会把 “3/10” 读成 “3／10”，也会在
  斜杠两侧塞空格。
- **页面稳定阈值取 6/64 bit**：同页两次截图的 dHash 距离实测 0–2（时间显示在
  变），换页普遍 > 20；取 6 既不把“秒数跳一下”当成换页，也不会漏掉真的翻页。
"""

import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from config import SAME_ROW_Y

# 仪表盘行右侧的动作按钮。OCR 偶尔把“前往答题”读成“前往 答题”，
# 归一化（去空白）后仍能命中，所以这里只列词，不列带空格的写法。
ACTION_WORDS = ("前往答题", "去答题", "继续答题", "开始答题")

# 进度 “3/10”；斜杠可能是全角，两侧可能带空格
PROGRESS_RE = re.compile(r"(\d+)\s*[/／⁄]\s*(\d+)")

# `dhash` 的边长与稳定阈值：64 位里差 6 位以内算“没动”
DHASH_SIZE = 8
STABLE_DISTANCE = 6

# 页面还没就绪时的占位文案。**这类画面是静止的**——转圈动画在截图里常常
# 落在同一姿态，dHash 会判“稳定”，实机上就撞上过：点进「学习强行」后
# 三帧距离全 0，但整屏只有 5 行，正中写着“加载中...”。所以“稳定”之外
# 还要单独问一句“加载完了吗”。
LOADING_WORDS = ("加载中", "正在加载", "加载失败", "请稍候", "载入中")


def fold(text):
    """只做 NFKC（全角转半角），保留空白：进度正则靠斜杠两侧的间隙。"""
    return unicodedata.normalize("NFKC", text or "")


def normalize(text):
    """匹配用的归一化：NFKC（全角转半角）+ 去掉所有空白 + 小写。

    NFKC 会把全角空格、全角数字、全角括号一并处理掉，所以
    “我的任务（3）”与“我的任务(3)”在匹配时是同一个串。
    """
    return re.sub(r"\s+", "", fold(text)).lower()


def looks_loading(lines):
    """这一屏是不是还在加载：命中 `LOADING_WORDS` 里任意一个就算。"""
    for _box, text in lines or ():
        blob = normalize(text)
        for word in LOADING_WORDS:
            if word in blob:
                return True
    return False


def box_span(box):
    """四点框的 (x0, y0, x1, y1)。"""
    xs = [point[0] for point in box]
    ys = [point[1] for point in box]
    return min(xs), min(ys), max(xs), max(ys)


def box_center(box):
    """四点框的中心坐标。"""
    x0, y0, x1, y1 = box_span(box)
    return (x0 + x1) / 2.0, (y0 + y1) / 2.0


# ======================================================================
# 词语点击链
# ======================================================================
def find_text(lines, want):
    """在 OCR 行里找 `want`，返回 `(中心坐标, 命中的原文)`；找不到返回 None。

    优先级：完全相等 → 以它开头 → 包含它。同一档里取最靠上的，
    再取最靠左的（页面上同一词出现两处时，上面的那个才是导航项）。
    """
    target = normalize(want)
    if not target:
        return None
    exact, prefix, partial = [], [], []
    for box, text in lines:
        norm = normalize(text)
        if not norm:
            continue
        if norm == target:
            exact.append((box, text))
        elif norm.startswith(target):
            prefix.append((box, text))
        elif target in norm:
            partial.append((box, text))
    for bucket in (exact, prefix, partial):
        if bucket:
            box, text = min(bucket, key=lambda item: (box_center(item[0])[1],
                                                      box_center(item[0])[0]))
            return box_center(box), text
    return None


# ======================================================================
# 仪表盘读数
# ======================================================================
@dataclass
class Row(object):
    """仪表盘的一行：左侧名称 + 右侧进度，可能还有一个动作按钮。"""

    y: float
    text: str
    done: Optional[int] = None
    total: Optional[int] = None
    action: Optional[Tuple[float, float]] = None
    items: List[Tuple[object, str]] = field(default_factory=list)

    @property
    def has_progress(self):
        return self.done is not None and self.total is not None

    @property
    def finished(self):
        """有进度且已完成；没有进度的行不算“做完”。"""
        return self.has_progress and self.done >= self.total

    @property
    def pending(self):
        """没做完：有进度但没满，或压根没有进度但带动作按钮。"""
        if self.has_progress:
            return self.done < self.total
        return self.action is not None


def _find_action(items):
    """行内找动作按钮中心；多个命中取最靠右（按钮总在右侧）。"""
    hits = []
    for box, text in items:
        norm = normalize(text)
        if any(normalize(word) in norm for word in ACTION_WORDS):
            hits.append(box)
    if not hits:
        return None
    return max((box_center(box) for box in hits), key=lambda pos: pos[0])


def dashboard_rows(lines, row_gap=SAME_ROW_Y):
    """把一屏 OCR 行聚成仪表盘行，从上到下返回。

    聚行按中心点 y 的邻近判定：先按 y 排序，与当前行的参考 y 相差不超过
    `row_gap` 就归入同一行。`row_gap` 给默认值但可调——不同 App 的行高
    差别很大，真机判错时先调这个数。
    """
    ordered = sorted(((box_center(box)[1], box_center(box)[0], box, text)
                      for box, text in lines),
                     key=lambda item: (item[0], item[1]))
    rows = []
    current = []
    ref_y = None
    for y, _x, box, text in ordered:
        if ref_y is None or abs(y - ref_y) <= row_gap:
            current.append((box, text))
            ref_y = y if ref_y is None else ref_y
        else:
            rows.append(current)
            current = [(box, text)]
            ref_y = y
    if current:
        rows.append(current)

    out = []
    for items in rows:
        ordered_items = sorted(items, key=lambda item: box_center(item[0])[0])
        text = " ".join(t for _box, t in ordered_items)
        match = PROGRESS_RE.search(fold(text))
        row = Row(y=min(box_center(box)[1] for box, _t in ordered_items),
                  text=text, items=ordered_items,
                  action=_find_action(ordered_items))
        if match:
            row.done = int(match.group(1))
            row.total = int(match.group(2))
        out.append(row)
    return out


def pick_pending(rows, require_action=True):
    """挑第一行没做完的；全做完或没有可执行的行返回 None。

    默认要求该行**带动作按钮**。仪表盘每行右侧都有「前往答题」，而答题页
    顶部那个题号「1/5」也会被读成进度——真机验收时就是这么撞上的：不要求
    按钮的话，程序会把“本题进度”当成“任务完成度”，在答题页上原地空转。
    没有按钮的行本来也点不动，跳过再滚屏更稳。

    优先看有进度的行（`done < total`）——那才是题库类仪表盘的主目标；
    只有全都满/全无进度时，才退而取带动作按钮的行（“去答题”一类）。
    """
    def usable(row):
        return row.action is not None if require_action else True

    for row in rows:
        if usable(row) and row.has_progress and row.done < row.total:
            return row
    for row in rows:
        if usable(row) and not row.has_progress and row.action is not None:
            return row
    return None


def progress_text(row):
    """日志用：`done/total` 或 `?`。"""
    if not row.has_progress:
        return "?"
    return "%d/%d" % (row.done, row.total)


# ======================================================================
# 任务卡片（真机「我的任务」页的形状）
# ======================================================================
# 这一页**不是** `3/10` 那种进度，而是一张卡三行：
#   风险传导  前往答题>            ← 标题行（带按钮）
#   任务目标 已练习 超目标 完成率    ← 表头行
#   20      22     (空)  110.00%  ← 数值行（空格是 OCR 没读到的）
# 所以卡片靠“这一行带按钮”起头，靠“表头词命中两列以上”认表头，数值按 x
# 归到最近的那一列。`METRIC_ROW_GAP` 是护栏：下一张卡的数值行如果离上一张
# 的表头太远，宁可丢掉也不能算进上一张（实机上「研发陪练」的 332 就差点
# 被算到「科技法规」头上）。
METRIC_WORDS = ("任务目标", "已练习", "超目标", "完成率")
METRIC_ROW_GAP = 300
PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
INT_RE = re.compile(r"^\d+$")

# 简答题不参与自动挑卡：实机上「风险传导」是简答题，点进去也没有选项可点。
DEFAULT_SKIP_WORDS = ("风险传导",)


@dataclass
class Card(object):
    """仪表盘上的一张任务卡。"""

    title: str
    y: float
    action: Optional[Tuple[float, float]] = None
    target: Optional[int] = None
    practiced: Optional[int] = None
    rate: Optional[float] = None
    items: List[Tuple[object, str]] = field(default_factory=list)

    @property
    def headroom(self):
        """离目标还差多少题；缺目标或缺已练习返回 None。"""
        if self.practiced is None or self.target is None:
            return None
        return max(0, self.target - self.practiced)

    def summary(self):
        """日志用：`重点业务 50/65 130.0%`。"""
        parts = [self.title]
        if self.target is not None or self.practiced is not None:
            parts.append("%s/%s" % (self.target if self.target is not None else "?",
                                    self.practiced if self.practiced is not None else "?"))
        if self.rate is not None:
            parts.append("%.1f%%" % self.rate)
        return " ".join(parts)


def _metric_headers(items):
    """表头行 → `[(中心 x, 列名)]`；命中不足两列就返回空（那是正文不是表头）。"""
    headers = []
    for box, text in items:
        blob = normalize(text)
        for word in METRIC_WORDS:
            if normalize(word) in blob:
                headers.append((box_center(box)[0], word))
                break
    return headers if len(headers) >= 2 else []


def _nearest_header(headers, x):
    return min(headers, key=lambda item: abs(item[0] - x))[1]


def _card_title(row):
    """标题行去掉按钮文字与末尾箭头。"""
    title = row.text
    for word in ACTION_WORDS:
        title = title.replace(word, "")
    return title.rstrip(">＞»› ").strip()


def cards(lines, row_gap=SAME_ROW_Y, metric_gap=METRIC_ROW_GAP):
    """把一屏 OCR 聚成任务卡；从上到下返回。"""
    out = []
    current = None
    headers = []
    header_y = None
    for row in dashboard_rows(lines, row_gap):
        if row.action is not None:
            current = Card(title=_card_title(row), y=row.y, action=row.action,
                           items=list(row.items))
            headers, header_y = [], None
            out.append(current)
            continue
        if current is None:
            continue
        found = _metric_headers(row.items)
        if found:
            if header_y is not None and row.y - header_y > metric_gap:
                # 离上一张卡的表头太远：这是下一张卡的表头，而那张卡在屏上
                # 没有按钮（实机「研发陪练」就是这样），认不出它，宁可丢。
                continue
            headers, header_y = found, row.y
            continue
        if not headers or header_y is None or row.y - header_y > metric_gap:
            continue
        for box, text in row.items:
            blob = normalize(text)
            column = _nearest_header(headers, box_center(box)[0])
            percent = PERCENT_RE.search(blob)
            if percent:
                if column == "完成率":
                    current.rate = float(percent.group(1))
                continue
            if not INT_RE.match(blob):
                continue
            if column == "任务目标":
                current.target = int(blob)
            elif column == "已练习":
                current.practiced = int(blob)
    return out


def pick_lightest(cards, skip_words=DEFAULT_SKIP_WORDS, require_action=True):
    """挑“答得最少”的那张卡：已练习升序，跳过 `skip_words`（简答题）。

    实机上这一页的卡都已达标（100%~168%），没有“没做完”的可挑；这种情况下
    合理的默认就是已练习数最小的那张——少答的题练起来最划算。没读到已练习
    的排最后，当作“不知道做了多少”。
    """
    def blocked(card):
        blob = normalize(card.title)
        return any(normalize(word) in blob for word in skip_words)

    pool = [card for card in cards
            if (card.action is not None or not require_action) and not blocked(card)]
    if not pool:
        return None
    pool.sort(key=lambda card: (card.practiced is None,
                                card.practiced if card.practiced is not None else 0,
                                card.y))
    return pool[0]


# ======================================================================
# 答题页判据（交给 Session 之前先确认“落对了”）
# ======================================================================
# 点完「前往答题」要能确认自己真的站在答题页上，否则上面那套“点选项”就是在
# 任务列表页上乱戳。实机上这一屏的固定特征：题型标签（`|单选题` 会被读成带竖线
# 的样子，`find_text` 用“包含”照样命中）+ 右上角题号 `1/5`。
QUIZ_KINDS = ("单选题", "多选题", "判断题", "不定项选择题", "填空题")


def quiz_page(lines):
    """这一屏是答题页吗：返回 `(题型, 第几题, 共几题)`，不是则 None。

    题号取**最靠上**的那一个：答题页顶部的 `1/5` 是本次练习的进度，正文里
    “1/2”一类数字不该被当成进度。
    """
    kind = None
    for word in QUIZ_KINDS:
        if find_text(lines, word) is not None:
            kind = word
            break
    if kind is None:
        return None
    index = total = None
    for row in dashboard_rows(lines):
        match = PROGRESS_RE.search(fold(row.text))
        if match:
            index, total = int(match.group(1)), int(match.group(2))
            break
    return kind, index, total


# ======================================================================
# 页面稳定性（dHash）
# ======================================================================
def dhash(frame, size=DHASH_SIZE):
    """灰度 dHash：返回 `size*size` 位的整数（默认 64 位）。

    只用 numpy，不引 PIL：帧本来就是 `(h, w, 3)` 的 RGB ndarray。
    转灰度取整数近似（0.299R + 0.587G + 0.114B），再缩到 (size+1)×size
    的块均值网格，比较左右相邻块的大小关系。
    """
    import numpy as np

    arr = np.asarray(frame)
    if arr.ndim == 3:
        gray = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1]
                + 0.114 * arr[:, :, 2])
    else:
        gray = arr.astype("float32")
    height, width = gray.shape[:2]
    if height < 2 or width < 2:
        return 0
    # 块均值：把图切成 (size+1) 列 × size 行
    ys = np.linspace(0, height, size + 1).astype(int)
    xs = np.linspace(0, width, size + 2).astype(int)
    cells = np.zeros((size, size + 1), dtype="float32")
    for row in range(size):
        y0, y1 = ys[row], max(ys[row] + 1, ys[row + 1])
        for col in range(size + 1):
            x0, x1 = xs[col], max(xs[col] + 1, xs[col + 1])
            cells[row, col] = gray[y0:y1, x0:x1].mean()
    bits = cells[:, 1:] > cells[:, :-1]
    value = 0
    for bit in bits.flatten():
        value = (value << 1) | int(bit)
    return value


def distance(left, right):
    """两个 dHash 的汉明距离（位不同个数）。"""
    return bin((left ^ right) & ((1 << 64) - 1)).count("1")


def is_stable(left, right, threshold=STABLE_DISTANCE):
    """两帧是否“没动”（距离不超过阈值）。"""
    return distance(left, right) <= threshold


# ======================================================================
# 配置段（params.supermode）：界面卡片与 S7.6 编排共用同一份归一化
# ======================================================================
# 计划里写死的三步：首页 → 学习强行 → 信息技术部 → 我的任务。前两步是
# 从这里开始点的，顺序不能省（部门页右侧的「我的任务」是“最近使用”带出来的）。
DEFAULT_APP_NAME = "数智江南"
# `package` 没配时编排用这个：留空**不能**退化成“当前前台包名”——从桌面起跑时
# 前台是 launcher，`launch_app(None)` 会拿 launcher 去 monkey 启动（真机取证：
# `data="com.huawei.android.launcher"`，命令直接失败），整条链路第一步就断了。
DEFAULT_PACKAGE = "com.jnbank.jnsg"
DEFAULT_STEPS = ("学习强行", "信息技术部", "我的任务")

# 取题通道：cdp 读 DOM（单题几毫秒），ocr 走经典链路；连不上时一律回退 OCR
DATA_SOURCES = ("ocr", "cdp")
# 默认 CDP（V4 S10）：DOM 读题比 OCR 快一个量级，且不会把“A.”读成“4.”；
# 连不上 WebView 时这一题自动回退 OCR，所以默认吃这条快路是安全的。
DEFAULT_SOURCE = "cdp"

# 答题数量上限（S10）：超能模式按识别到的“已答/未答”自己算，
# 未答数量上浮 10% 当作本次最多答几题——上浮是给“同题重进/判错重答”留的余量。
AUTO_LIMIT_RATIO = 1.1

MAX_STEPS = 8                  # 再长多半是手滑贴了一整段文字进来
# 分隔符：NFKC 之后全角箭头/斜杠/竖线都折成半角，但箭头本身还是 U+2192
STEP_SPLIT_RE = re.compile(r"->|→|>|/|\||、|;|,|\n")


def steps_to_text(steps):
    """`[{"find": "A"}, ...]` 或 `["A", ...]` → `"A → B → C"`（给界面一行字）。"""
    words = []
    for item in steps or ():
        word = item.get("find") if isinstance(item, dict) else item
        if isinstance(word, str) and word.strip():
            words.append(word.strip())
    return " → ".join(words)


def split_steps(text):
    """把用户敲的一行字拆成步骤词：`A → B`、`A/B`、`A、B`、换行都认。

    空串与多余分隔符直接丢掉（`A → ` 不该产生一个空步骤），最多 `MAX_STEPS`
    步。**不去重**：同一步链里连着点两次同一个词是合理的（返回再进去）。
    """
    if not isinstance(text, str):
        return []
    folded = unicodedata.normalize("NFKC", text)
    words = [part.strip() for part in STEP_SPLIT_RE.split(folded)]
    return [word for word in words if word][:MAX_STEPS]


def step_words(config):
    """从归一化后的配置里取步骤词；配置缺段时回 `DEFAULT_STEPS`。"""
    steps = (config or {}).get("steps")
    if not isinstance(steps, list):
        return list(DEFAULT_STEPS)
    return [entry["find"] for entry in steps if isinstance(entry, dict)
            and entry.get("find")]


def _as_flag(value, default):
    """开关值容错：与 `ui.params_model` 同口径（它还要区分“认没认出”）。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off", ""):
            return False
    return default


def _as_text(value, default):
    return value.strip() if isinstance(value, str) and value.strip() else default


def _step_entries(raw):
    """把三种写法（dict 列表 / 字符串列表 / 一整行字）统一成 `[{"find": ...}]`。

    三种写法都可能得到空词表（`""`、`[]`、`[{"find": " "}]`），空链不合法：
    一律回默认三步——界面删空输入框不该让下一步没有起点可点。
    """
    if isinstance(raw, str):
        words = split_steps(raw)
    elif isinstance(raw, (list, tuple)):
        words = []
        for item in raw:
            word = item.get("find") if isinstance(item, dict) else item
            if isinstance(word, str) and word.strip():
                words.append(word.strip())
            if len(words) >= MAX_STEPS:
                break
    else:
        words = []
    return [{"find": word} for word in words] \
        or [{"find": word} for word in DEFAULT_STEPS]


def normalize_config(raw):
    """`params.supermode` 归一化：**管到的键**填全，没管的键原样留着。

    只碰 `enabled` / `app_name` / `package` / `steps` / `data_source` 五个键；
    `expand_depth`、`max_refresh` 之类留给 S7.6，手改过的值不许被这里抹掉。

    缺省即“开着、走 CDP、包名用数智江南那个”（S10 按用户要求改的口径）：
    超能模式是主用法，默认关掉等于每台机器第一次跑都要先去答题页打开一次。
    """
    data = dict(raw) if isinstance(raw, dict) else {}
    out = dict(data)
    out["enabled"] = _as_flag(data.get("enabled"), True)
    out["app_name"] = _as_text(data.get("app_name"), DEFAULT_APP_NAME)
    out["package"] = _as_text(data.get("package"), DEFAULT_PACKAGE)
    out["steps"] = _step_entries(data.get("steps"))
    source = str(data.get("data_source") or "").strip().lower()
    out["data_source"] = source if source in DATA_SOURCES else DEFAULT_SOURCE
    return out


def auto_limit(target, practiced):
    """按“任务目标 / 已练习”算本次最多答几题；不知道目标返回 0（=不算）。

    未答 = 目标 - 已练习，再上浮 `AUTO_LIMIT_RATIO`（10%）。目标读完就
    凑成 1 题下限：宁可多答一道，也不要因为“已经超额”直接判 0 题不动。
    """
    if target is None:
        return 0
    try:
        total = int(target)
    except (TypeError, ValueError):
        return 0
    if total <= 0:
        return 0
    try:
        done = int(practiced) if practiced is not None else 0
    except (TypeError, ValueError):
        done = 0                       # 认不出的“已练习”按 0 算，宁可多答几题
    pending = max(0, total - done)
    return max(1, int(math.ceil(pending * AUTO_LIMIT_RATIO)))
