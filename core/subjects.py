# -*- coding: utf-8 -*-
"""刷题科目清单（V4 S11）：用户写一行字，决定这一轮只刷哪些科目。

超能模式原先在「我的任务」页按“已练习最少”挑一张卡，刷完一张就停。S11 改成
**按清单排队**（真机 2026-12-02 反馈）：

    [重点业务][科技法规][研发陪练](LINUX|JAVA|SQL)

- 方括号里是顶级科目卡（页面上带“任务目标 / 已练习”的那几张）；
- 紧跟的圆括号是**大类下的子科目**：研发陪练里只刷 LINUX / JAVA / SQL，
  PYTHON / VUE / HTML 不碰（大类里不是所有小科目都要刷够）；
- 只写大类不写括号 = 这一类里所有子科目都算。

写法宽容：方括号可省（`研发陪练(LINUX|JAVA)`）、全角括号与竖线、顿号、斜杠、
逗号都当分隔符。**空串 = 不筛选**，退回老规则（已练习最少的那张卡）。

S22 起清单分两类：选择题（本文件原来的写法）与**简答题**（默认 `[风险传导]`）。
两类各一行字、各排各的队，靠 `Rule.essay` 记住这一条属于哪一类——简答题的
页面是聊天页、由 CDP 驱动，和选择题的答题页完全不是一套动作，编排必须能
一眼分开。

归一化与 `core.supermode.normalize` 同口径（NFKC + 去空白 + 小写），但本模块
不 import 它：`normalize_config` 要 import 这里的默认值，反向 import 成环。
"""

import re
import unicodedata

# 默认清单：用户给的例子，直接当默认值
DEFAULT_TEXT = "[重点业务][科技法规][研发陪练](LINUX|JAVA|SQL)"
# 简答题默认清单（S22）：风险传导陪练是聊天页，答法见 `core/essay.py`
DEFAULT_ESSAY_TEXT = "[风险传导]"

# `[名字](子项|子项)`；方括号内的名字不缺字符，圆括号可有可无
BRACKET_RE = re.compile(r"[\[［]([^\]］]+)[\]］]\s*(?:[(（]([^)）]*)[)）])?")
# 没写方括号时的单条：`名字(子项|子项)`
CHUNK_RE = re.compile(r"^(.+?)\s*[(（]([^)）]*)[)）]\s*$")
# 子项分隔：竖线 / 斜杠 / 顿号 / 逗号 / 空白
CHILD_SPLIT_RE = re.compile(r"[|｜/／、,，;；\s]+")
# 顶级分隔：顿号 / 逗号 / 空白（竖线留给子项，免得把 `A|B` 拆成两个科目）
TOP_SPLIT_RE = re.compile(r"[、,，;；\s]+")


def norm(text):
    """匹配用的归一化：NFKC（全角转半角）+ 去所有空白 + 小写。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).lower()


class Rule(object):
    """一条科目规则：顶级科目名 + 可选子项白名单 + 属于哪一类题型。"""

    __slots__ = ("name", "children", "essay")

    def __init__(self, name, children=(), essay=False):
        self.name = (name or "").strip()
        self.children = tuple(c for c in children if c)
        # S22：简答题的页面是聊天页、由 CDP 驱动，和选择题完全两套动作
        self.essay = bool(essay)

    @property
    def key(self):
        return (norm(self.name), self._children_norm)

    @property
    def _children_norm(self):
        return tuple(norm(text) for text in self.children)

    def label(self):
        """日志与界面用的原样写法：`[研发陪练](LINUX|JAVA)`。"""
        if not self.children:
            return "[%s]" % self.name
        return "[%s](%s)" % (self.name, "|".join(self.children))

    def __eq__(self, other):
        return (isinstance(other, Rule) and self.key == other.key
                and self.essay == other.essay)

    def __hash__(self):
        return hash(self.key + (self.essay,))

    def __repr__(self):                    # 调试用
        return "Rule(%r, %r, essay=%r)" % (self.name, self.children,
                                           self.essay)

    def matches(self, title, group=""):
        """这张卡属不属于本规则。

        - 写了子项：**只看子科目名**。大类名不可靠——列表滚动后标题会翻出
          屏幕，OCR 还会把「研发陪练」切成半个词（真机读到过 `?/LINUX`），
          拿它做判据会把该刷的卡漏掉。大类名只用于日志与去重键，由
          `SupermodeFlow` 归一到清单里写的那个；
        - 没写子项：卡名等于大类名（含它下面所有子项），或子科目名直接就是它。
        """
        name = norm(self.name)
        title = norm(title)
        group = norm(group)
        if not name or not title:
            return False
        if self.children:
            return title in self._children_norm
        if group == name:
            return True
        return title == name


def _rule(name, children_text=None, essay=False):
    children = () if children_text is None else tuple(
        part for part in CHILD_SPLIT_RE.split(children_text) if part)
    return Rule(name, children, essay=essay)


def parse(text, essay=False):
    """一行字 → 规则列表（按用户写的顺序）。认不出/空串返回空列表。"""
    if not isinstance(text, str):
        return []
    # NFKC 让全角括号、全角竖线、全角括号先折成半角，正则只写一套
    source = unicodedata.normalize("NFKC", text).strip()
    if not source:
        return []
    rules = []
    for name, children in BRACKET_RE.findall(source):
        rules.append(_rule(name, children if children else None, essay=essay))
    if not rules:
        for chunk in TOP_SPLIT_RE.split(source):
            chunk = chunk.strip()
            if not chunk:
                continue
            hit = CHUNK_RE.match(chunk)
            if hit:
                rules.append(_rule(hit.group(1), hit.group(2), essay=essay))
            else:
                rules.append(_rule(chunk, essay=essay))
    # 去重保序：手滑把同一个科目写两遍不该刷两轮
    out = []
    for rule in rules:
        if not rule.name or rule in out:
            continue
        out.append(rule)
    return out


def summary(rules):
    """日志用：`[重点业务]、[科技法规]、[研发陪练](LINUX|JAVA|SQL)`。"""
    return "、".join(rule.label() for rule in rules or ())
