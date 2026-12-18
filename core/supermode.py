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
from core import subjects

# 仪表盘行右侧的动作按钮。OCR 偶尔把“前往答题”读成“前往 答题”，
# 归一化（去空白）后仍能命中，所以这里只列词，不列带空格的写法。
ACTION_WORDS = ("前往答题", "去答题", "继续答题", "开始答题")

# 进度 “3/10”；斜杠可能是全角，两侧可能带空格。真机还见过 `0./60题`
# （OCR 在数字后面多点了一个点），所以允许数字与斜杠之间夹一个点。
PROGRESS_RE = re.compile(r"(\d+)\s*[.。·]?\s*[/／⁄]\s*(\d+)")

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
# 顶级科目是一张卡三行：
#   风险传导  前往答题>            ← 标题行（带按钮）
#   任务目标 已练习 超目标 完成率    ← 表头行
#   20      22     (空)  110.00%  ← 数值行（空格是 OCR 没读到的）
# 所以卡片靠“这一行带按钮”起头，靠“表头词命中两列以上”认表头，数值按 x
# 归到最近的那一列。`METRIC_ROW_GAP` 是护栏：下一张卡的数值行如果离上一张
# 的表头太远，宁可丢掉也不能算进上一张（实机上「研发陪练」的 332 就差点
# 被算到「科技法规」头上）。
#
# 大类的子科目是另一副样子（2026-12-02 真机 `screenPNG/2026.12.02-raw`）：
#   研发陪练                        ← 大类名（纯标题行，没有按钮）
#   已练习 完成率 / 0  0.00%        ← 这一类的汇总（不是子科目的）
#   LINUX              前往答题>    ← 子科目标题行（按钮在这一行）
#   0 / 60 题  完成率 0.00%         ← 子科目的进度在**下一行**
# 所以“带按钮但自己没有进度”的行先按卡片建出来，紧跟的下一行若带 `a / b 题`
# 就补上任务目标与已练习，并把上面最近的大类名记进 `group`。
#
# 大类名要**被它自己的汇总行确认**才算数：页面标题「我的任务」也是纯标题行，
# 但下面直接就是卡片；大类名下面紧跟的是「已练习 / 完成率」汇总（见 `cards`）。
#
# 第三列的列名会随进度变：没做完是「距目标」，做多了是「超目标」。两个都认，
# 「超目标」还兼作达标证据（见 `Card.finished`）——真机 2026-12-02 那屏
# 「重点业务」就是靠它确认“已经超了 6 题”。
METRIC_WORDS = ("任务目标", "已练习", "距目标", "超目标", "完成率")
METRIC_ROW_GAP = 300
# 大类名与它最后一行子科目之间隔着 6 行子科目（LINUX…SQL），实测 ~1700px；
# 这个数只用来防“隔了一个章节还挂在前一个大类名下”，不必抠得很紧。
GROUP_GAP = 2200
PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
INT_RE = re.compile(r"^\d+$")

# 简答题不参与自动挑卡：实机上「风险传导」是简答题，点进去也没有选项可点。
DEFAULT_SKIP_WORDS = ("风险传导",)


@dataclass
class Card(object):
    """仪表盘上的一张任务卡。

    `group` 是子科目所属的大类名（「研发陪练」下那个 LINUX 就是 `group="研发陪练"`）；
    顶级科目卡为空。刷题清单靠它区分“大类的某个子科目”。
    """

    title: str
    y: float
    action: Optional[Tuple[float, float]] = None
    target: Optional[int] = None
    practiced: Optional[int] = None
    rate: Optional[float] = None
    gap: Optional[int] = None       # 第三列：距目标（没做完）或超目标（做多了）
    over: bool = False              # 第三列的列名是「超目标」
    items: List[Tuple[object, str]] = field(default_factory=list)
    group: str = ""
    inferred: bool = False          # 目标格没读到、按完成率反推出来的（S19）
    aggregate: bool = False         # 数字只拿到「大科目」汇总（科目维度，不能反推）
    essay: bool = False             # S22：这张卡是简答题（聊天页，CDP 驱动）

    @property
    def headroom(self):
        """离目标还差多少题；缺目标或缺已练习返回 None。"""
        if self.practiced is None or self.target is None:
            return None
        return max(0, self.target - self.practiced)

    @property
    def finished(self):
        """这张卡算不算已经做完（S15）。三条证据任意一条成立就算：

        1. 已练习 ≥ 任务目标——最直接的一条；
        2. 完成率 ≥ 100%——表头切坏、已练习没读到时用它兜底；
        3. 第三列写着「超目标」且大于 0——这一列本身就是“做多了”。

        只认一条会把 OCR 的排版差异算成“没做完”，真机 2026-12-02 就是
        这样把已经 112% 的「重点业务」又刷了一遍。
        """
        if self.practiced is not None and self.target is not None \
                and self.practiced >= self.target:
            return True
        if self.rate is not None and self.rate >= 100.0:
            return True
        return self.over and bool(self.gap)

    def finish_note(self):
        """日志用：达标依据。"""
        if self.target is not None and self.practiced is not None:
            note = "已练习 %d / 目标 %d" % (self.practiced, self.target)
            if self.rate is not None:
                note += "，完成率 %.1f%%" % self.rate
            return note
        if self.rate is not None:
            return "完成率 %.1f%%" % self.rate
        return "超目标 %d" % self.gap

    def label(self):
        """日志用：`研发陪练/LINUX`、`科技法规`。"""
        return "%s/%s" % (self.group, self.title) if self.group else self.title

    def summary(self):
        """日志用：`重点业务 50/65 130.0%`；目标反推的、只拿到科目维度的会标出来。"""
        parts = [self.label()]
        if self.target is not None or self.practiced is not None:
            parts.append("%s/%s" % (self.target if self.target is not None else "?",
                                    self.practiced if self.practiced is not None else "?"))
        if self.rate is not None:
            parts.append("%.1f%%" % self.rate)
        if self.inferred:
            parts.append("（目标反推）")
        if self.aggregate:
            parts.append("（科目维度）")
        return " ".join(parts)


def _metric_headers(items):
    """表头行 → `[(中心 x, 列名)]`；命中不足两列就返回空（那是正文不是表头）。

    一个框里挤了多个列名时（真机 2026-12-02 把「任务目标．已练习」读成一格，
    另一格是「超目标．完成率」），按字宽把这格切开、各自估算中心——不切的话
    每格只能命中第一个词，「已练习」整列凭空消失，下面的数值就会串列（50 被
    56 盖掉，读成“目标 56 / 已练习 ?”，于是这张已经 112% 的卡又被选去刷）。
    """
    headers = []
    for box, text in items:
        blob = normalize(text)
        if not blob:
            continue
        hits = []
        for word in METRIC_WORDS:
            at = blob.find(word)
            if at >= 0:
                hits.append((at, word))
        if not hits:
            continue
        hits.sort()
        if len(hits) == 1:
            headers.append((box_center(box)[0], hits[0][1]))
            continue
        x0, _y0, x1, _y1 = box_span(box)
        width = x1 - x0
        for at, word in hits:
            headers.append((x0 + width * (at + len(word) / 2.0) / len(blob), word))
    return headers if len(headers) >= 2 else []


def _nearest_header(headers, x):
    return min(headers, key=lambda item: abs(item[0] - x))[1]


def _summary_row(row):
    """这一行像不像「已练习 / 完成率」这种汇总表头。

    跟 `_metric_headers` 的分工：那个要按列对位读数字，必须看到两个以上的
    **框**；这里只回答“这一行是大类的汇总吗”，所以 OCR 把两格并成一个框
    （真机读到过 `已练习完成率`）也算。
    """
    hits = [word for word in METRIC_WORDS if word in normalize(row.text)]
    return len(hits) >= 2


def _card_title(row):
    """标题行去掉按钮文字与末尾的箭头/冒号。

    真机「SQL」被 OCR 读成 `SQL:`（子科目行末尾常有冒号），不剥掉就匹配不上
    清单里的 `SQL`。
    """
    title = row.text
    for word in ACTION_WORDS:
        title = title.replace(word, "")
    return title.rstrip(">＞»›:：.。·|-_ ").strip()


def _plain_title(items):
    """子科目行的标题：取动作按钮之前的那几格，去掉进度、百分比与表头词。

    真机上这一行的右半截是 `0 / 60 题  完成率 0.00%  前往答题>`，左半截才是
    科目名（`LINUX`）；也有 OCR 把两者并进同一个框的情况，所以按“进度正则
    之前的文字”截断，比按格子取更稳。
    """
    parts = []
    for _box, text in items:
        blob = normalize(text)
        if not blob:
            continue
        if any(normalize(word) in blob for word in ACTION_WORDS):
            break
        parts.append(fold(text))
    joined = " ".join(parts)
    joined = PROGRESS_RE.split(joined)[0]
    joined = PERCENT_RE.split(joined)[0]
    for word in ("完成率", "已练习", "任务目标", "距目标", "超目标") + ACTION_WORDS:
        joined = joined.replace(word, " ")
    return joined.strip(" >＞»›·|-_")


def _rate_of(items):
    """行内百分比（`完成率 0.00%` → 0.0）；没有返回 None。"""
    for _box, text in items:
        hit = PERCENT_RE.search(fold(text))
        if hit:
            return float(hit.group(1))
    return None


def _read_metrics(card, headers, items):
    """数值行 → `target` / `practiced` / `gap` / `rate`（S15）。

    先按表头列对位；OCR 把表头并成一格时（真机 2026-12-02：`任务目标．已练习`
    一格、`超目标．完成率` 一格），「已练习」那一列可能整列丢失，50 和 56 就都
    落到「任务目标」上（56 把 50 盖掉）。这时按 x 顺序兜底：第一格任务目标、
    第二格已练习、第三格缺口——这三列在顶级卡上是固定排布。

    完成率不看列名：卡片数值行里出现的百分比就是它（列名读丢的时候尤其要认）。
    """
    numbers = []
    percent = None
    for box, text in items:
        blob = normalize(text)
        hit = PERCENT_RE.search(blob)
        if hit:
            if percent is None:
                percent = float(hit.group(1))
            continue
        if INT_RE.match(blob):
            numbers.append((box_center(box)[0], int(blob)))
    numbers.sort()
    columns = set(name for _x, name in headers)
    for x, value in numbers:
        column = _nearest_header(headers, x)
        if column == "任务目标":
            card.target = value
        elif column == "已练习":
            card.practiced = value
        elif column in ("距目标", "超目标"):
            card.gap = value
            card.over = column == "超目标"
    if len(numbers) >= 2 and card.practiced is None \
            and ("任务目标" not in columns or "已练习" not in columns):
        # 表头缺了「任务目标」或「已练习」：两列以上的数字只能按从左到右认。
        # 两列都在时**不许**这么猜——那种情况多半是「已练习」那格没认出来，
        # 猜下去就会把「距目标 8」当成本科已练了 8 题。
        card.target = numbers[0][1]
        card.practiced = numbers[1][1]
        if len(numbers) > 2:
            card.gap = numbers[2][1]
    if percent is not None and card.rate is None:
        card.rate = percent


def _subject_dimension(headers):
    """这一行表头是不是「大科目」的汇总：只有已练习/完成率，没有题目维度那几列。

    真机 2026-12-04（`_build/s20_live/phone_after1.png`）：「研发陪练」这张大科目
    下面只给 `已练习` 与 `完成率` 两列。**这两个数不是同一个维度**——

    - 完成率 = 已完成的小科目数 / 小科目总数（科目数之间的运算）；
    - 已练习 = 各小科目已完成题数的累加（题目数之间的运算）。

    所以相除求不出题目目标：`138 × 100 / 33.33` 会算出 414，看着像模像样，其实
    没有任何意义。这种表头下面的数字因此一律不读进卡片（见 `cards`），
    `_infer_target` 也就没有机会在它身上开火。
    """
    columns = set(name for _x, name in headers)
    if not columns:
        return False
    return "任务目标" not in columns and not (columns & {"距目标", "超目标"})


def _infer_target(practiced, rate, gap=None, over=False):
    """按完成率反推任务目标（S19）：`已练习 / 完成率`；推不出来返回 None。

    真机 2026-12-03：数值行最左边「任务目标」那一格 OCR 漏读，只剩 `16` 与
    `32.0%`，一张「科技法规」就被读成「目标 ? / 已练习 16」，日志打出
    `科技法规 ?/16 32.0%`，`flow._needs` 判“读不到任务目标”直接跳过——明明还差
    34 题没练。完成率本身就是 `已练习 / 目标`，能反推：16 / 32.0% = 50，正好是
    上一轮同一张卡读到的目标。

    只在**反推值自洽**时才用，宁缺毋滥：

    - 完成率为 0 或缺——分母没了，不猜；
    - 取整后重算完成率，与原值差 ≤ 0.05（百分比两位小数的量化误差）；
    - 目标不能小于已练习；
    - 第三列「距目标」在的话要对上：`目标 - 已练习 == 距目标`（这是另一个独立
      数字，拿它复核能挡住“完成率那格读花了”的情况）。

    前提是这两个数**同属题目维度**（完成率 = 已练习 / 目标）。大科目的汇总不是：
    它的完成率按科目数算、已练习按题目数算（见 `_subject_dimension`），拿它反推
    出来的目标纯属假数，所以那种卡在 `cards()` 里就标成 `aggregate`，不进这里。
    """
    if not practiced or not rate or rate <= 0:
        return None
    target = int(round(practiced * 100.0 / rate))
    if target < practiced:
        return None
    if abs(practiced * 100.0 / target - rate) > 0.05:
        return None
    if gap is not None and not over and target - practiced != gap:
        return None
    return target


def _bare_title(row):
    """这一行是不是“纯标题”（没有按钮、没有进度、不是表头/数值行）。

    回到 `""` 表示不是。实机「研发陪练」就是这样一行，它下面紧跟“已练习 /
    完成率”表头与数值，再下面才是 LINUX / PYTHON 这些子科目行。

    注意页面标题（「我的任务」）同样满足这些条件；是不是大类名由调用方按
    “下一行是不是汇总表头”再判一次。
    """
    if row.action is not None:
        return ""
    if PROGRESS_RE.search(fold(row.text)):
        return ""
    if _metric_headers(row.items):
        return ""
    if PERCENT_RE.search(fold(row.text)):
        return ""
    if INT_RE.match(normalize(row.text)):
        return ""
    return _plain_title(row.items)


def _group_of(group, group_y, y, group_gap):
    """这一行归哪个大类：`""` 表示不是大类的子科目。

    `group_y=None` 表示大类名是**上一屏**认到的（列表滚动后标题已经翻出去），
    这种继承来的整屏都算它下面。
    """
    if not group:
        return ""
    if group_y is None:
        return group
    return group if y - group_y <= group_gap else ""


def cards(lines, row_gap=SAME_ROW_Y, metric_gap=METRIC_ROW_GAP,
          group_gap=GROUP_GAP, inherit_group=""):
    """把一屏 OCR 聚成任务卡；从上到下返回。

    两类卡都收：

    - 顶级科目卡：标题+按钮 / 表头 / 数值三行，数值按表头列对位；
    - 大类的子科目：标题+按钮一行、`0 / 60 题  完成率 0.00%` 一行，前一行
      建卡、后一行补数字，并带上所属大类名（`group`）。

    `inherit_group` 给“翻了一屏之后大类标题已经看不见”的场合：调用方把上一屏
    认到的大类名传进来，这一屏的子科目就都算它的。
    """
    out = []
    current = None
    headers = []
    header_y = None
    group = inherit_group    # 最近一个**确认过**的大类名
    group_y = None
    pending = None           # 刚读到的纯标题行，等下一行决定它是不是大类名
    for row in dashboard_rows(lines, row_gap):
        bare = _bare_title(row)
        if bare:
            # 纯标题行有两种：大类名（「研发陪练」）与页面标题（「我的任务」）。
            # 区别在下一行——大类名紧跟一格「已练习 / 完成率」汇总，页面标题
            # 下面直接就是卡片。先记下，等下一行再定，别把页面标题当大类。
            pending = (bare, row.y)
            continue
        found = _metric_headers(row.items)
        if pending is not None:
            if found or _summary_row(row):
                group, group_y = pending          # 大类名被自己的汇总行确认
                pending = None
            elif row.action is not None:
                pending = None                    # 页面标题：下面是卡片
        if row.action is not None:
            progress = PROGRESS_RE.search(fold(row.text))
            if progress and not found:
                # 进度与按钮挤在同一行（真机还没见过，留一道兜底）
                current = Card(title=_plain_title(row.items), y=row.y,
                               action=row.action,
                               target=int(progress.group(2)),
                               practiced=int(progress.group(1)),
                               rate=_rate_of(row.items),
                               items=list(row.items),
                               group=_group_of(group, group_y, row.y,
                                               group_gap))
                headers, header_y = [], None
                out.append(current)
                continue
            # 标题行带按钮：顶级科目卡，或大类的子科目（数字在下一行）
            current = Card(title=_card_title(row), y=row.y, action=row.action,
                           items=list(row.items),
                           group=_group_of(group, group_y, row.y, group_gap))
            headers, header_y = [], None
            out.append(current)
            continue
        if current is None:
            continue
        if found:
            if current.target is not None \
                    or (header_y is not None
                        and row.y - header_y > metric_gap):
                # 这张卡的数已经读到了，或者离上一张的表头太远：都是**下一个
                # 区块**的表头（实机「研发陪练」的汇总就紧跟在其后），它上面
                # 那行没有按钮，认不出它，宁可丢也不能把上一张的数盖掉。
                headers, header_y = [], None
                continue
            if _subject_dimension(found):
                # 紧跟其后的不是这张卡的数，而是「大科目」的汇总：只有 已练习 /
                # 完成率，且完成率按**科目数**算（已完成小科目数 / 总科目数），
                # 与已练习（题目数累加）不是同一维度。读进来会串成假目标，
                # 数字一律不要。只有这张卡自己一个数都没读到时才留标记——否则
                # 它自己的数值行已经给了答案，S19 该反推还是要反推。
                if current.practiced is None and current.rate is None:
                    current.aggregate = True
                headers, header_y = [], None
                continue
            headers, header_y = found, row.y
            # 带三行指标的才是顶级卡；大类汇总那两行不算，别把子科目顶掉
            current.group = ""
            continue
        progress = PROGRESS_RE.search(fold(row.text))
        if progress and current.target is None \
                and row.y - current.y <= metric_gap:
            # 子科目的进度行：`0 / 60 题  完成率 0.00%`
            current.target = int(progress.group(2))
            current.practiced = int(progress.group(1))
            current.rate = _rate_of(row.items)
            headers, header_y = [], None
            continue
        if not headers or header_y is None or row.y - header_y > metric_gap:
            continue
        _read_metrics(current, headers, row.items)
    for card in out:
        # 目标那格漏读、但已练习与完成率都在：按完成率反推一次（S19）。放在
        # 扫完之后，是因为数值行偶尔被 OCR 拆成两行，百分比会晚一步才读到。
        # 只拿到「大科目」汇总的卡不在此列：那两个数不同维度，反推出来是假数（S20）。
        if card.target is None and card.practiced is not None \
                and not card.aggregate:
            target = _infer_target(card.practiced, card.rate,
                                   card.gap, card.over)
            if target is not None:
                card.target, card.inferred = target, True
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


# 简答陪练聊天页的 OCR 特征（S22）：底部是「按住说话」（语音模式），解析完
# 右下角是「下一题」。两个都有才算——只认「下一题」会把选择题判分页也算进来，
# 只认「陪练」会在任务列表（卡片名就叫风险传导陪练）上误判。
ESSAY_VOICE_WORD = "按住说话"
ESSAY_TITLE_WORD = "陪练"
ESSAY_NEXT_WORD = "下一题"


def essay_page(lines):
    """这一屏是不是简答陪练聊天页（OCR 判据，只给“退出去没”兜底用）。

    简答题真正的状态判定走 CDP（`core/essay.py`）；这里只回答一件事：
    按返回之后还赖在聊天页上吗。判据宽一点没关系——多退一次总比停在
    聊天页上被当成“没有任务卡了”收工强。
    """
    texts = " ".join(text for _box, text in lines or ())
    if ESSAY_VOICE_WORD in texts:
        return True
    return ESSAY_TITLE_WORD in texts and ESSAY_NEXT_WORD in texts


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
# `package` 没配时编排用这个：留空**不能**退化成“当前前台包名”——从桌面起跑时
# 前台是 launcher，`launch_app(None)` 会拿 launcher 去 monkey 启动（真机取证：
# `data="com.huawei.android.launcher"`，命令直接失败），整条链路第一步就断了。
DEFAULT_PACKAGE = "com.jnbank.jnsg"
# 默认步骤链：首页 → 学习强行 → 信息技术部 → 我的任务。前两步是从这里开始点的，
# 顺序不能省（部门页右侧的「我的任务」是“最近使用”带出来的）。界面上这三个词是
# 用户自己填的（`params.supermode.steps`），清空输入框才回这条默认链。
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

    只碰 `enabled` / `package` / `steps` / `data_source` / `subjects` /
    `essay_subjects` 六个键；`expand_depth`、`max_refresh` 之类留给 S7.6，
    手改过的值不许被这里抹掉。

    缺省即“开着、走 CDP、包名用默认那个”（S10 按用户要求改的口径）：
    超能模式是主用法，默认关掉等于每台机器第一次跑都要先去答题页打开一次。

    老文件里的 `app_name`（S13 之前写死的应用名）会被摘掉：日志一律念包名，
    界面上也没有“应用名称”这一栏，留着只会让换个包跑时念错名字。
    """
    data = dict(raw) if isinstance(raw, dict) else {}
    out = dict(data)
    out.pop("app_name", None)
    out["enabled"] = _as_flag(data.get("enabled"), True)
    out["package"] = _as_text(data.get("package"), DEFAULT_PACKAGE)
    out["steps"] = _step_entries(data.get("steps"))
    source = str(data.get("data_source") or "").strip().lower()
    out["data_source"] = source if source in DATA_SOURCES else DEFAULT_SOURCE
    out["subjects"] = _subjects_text(data.get("subjects"))
    # 简答题清单（S22）：与选择题同一套写法，缺省 `[风险传导]`
    out["essay_subjects"] = _essay_subjects_text(data.get("essay_subjects"))
    return out


def _subjects_text(value):
    """刷题科目清单（S11）：缺省用默认清单，**显式空串保留**（= 不筛选）。

    与 `_as_text` 的区别就在这里：科目清单清空是用户的合法选择（回到老规则：
    挑已练习最少的卡），不该被默认值顶回来。
    """
    if value is None:
        return subjects.DEFAULT_TEXT
    if not isinstance(value, str):
        return subjects.DEFAULT_TEXT
    return value.strip()


def _essay_subjects_text(value):
    """简答题清单（S22）：缺省 `[风险传导]`；显式空串保留（= 不刷简答题）。"""
    if value is None:
        return subjects.DEFAULT_ESSAY_TEXT
    if not isinstance(value, str):
        return subjects.DEFAULT_ESSAY_TEXT
    return value.strip()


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
