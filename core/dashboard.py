# -*- coding: utf-8 -*-
"""超能模式的仪表盘下钻（V4 S7.3）。

分工：`core.spine.Spine` 负责“怎么走到某一页”，`core.supermode` 负责“这一页
上有什么”，本模块负责中间那步——**走到「我的任务」页、读卡、挑一张、点
「前往答题」**。点进答题页之后就把控制权交出去，答题仍由 `Session` 负责，
本模块不碰题目、不点选项。

实机上的链路（用户纠正过一次）：首页 → 学习强行 → **信息技术部** → 我的任务。
部门页右侧那条「我的任务」是“最近使用”带出来的，跟部门过滤无关；先把部门点
了才有意义，所以 `TASK_STEPS` 是三步，不是两步。

这一页的读法见 `core.supermode.cards`：一张卡三行（标题+按钮 / 表头 / 数值），
不是 `3/10` 那种进度。挑卡规则见 `pick_lightest`：已练习数最少的那张，跳过
简答题（实机「风险传导」是简答题，进去没有选项可点）。

S11 起多了 `locate()`：找卡要能“翻屏找”——大类（研发陪练）下面的子科目常在
第二屏，而点击坐标只对**当前这一屏**有效，所以边翻边认、认到就在那一屏点。
"""

from core import supermode as sm
from core.hooks import emit

# 首页 → 学习强行 → 信息技术部 → 我的任务。顺序不能省：直接点部门页上
# “最近使用”里的「我的任务」也能进，但那不是这个部门的任务列表。
# 默认值住在 `core.supermode`（配置段归一化也用同一份），这里只取个短名。
TASK_STEPS = sm.DEFAULT_STEPS

# 「我的任务」一屏放不下全部任务（科技法规 + 研发陪练 + 六个子科目 ≈ 两屏），
# 找卡时最多往下翻几屏。翻太多等于把整页扫一遍，慢且容易被中途的弹窗打断。
MAX_SCREENS = 4


class Dashboard(object):
    """在「我的任务」页上读数、挑卡、进答题页。"""

    def __init__(self, spine, steps=TASK_STEPS,
                 skip_words=sm.DEFAULT_SKIP_WORDS):
        self.spine = spine
        self.steps = tuple(steps)
        self.skip_words = tuple(skip_words)

    # ------------------------------------------------------------------
    def _log(self, message):
        emit(self.spine.hooks, "on_log", message)

    # ------------------------------------------------------------------
    def open(self, package=None):
        """启动 App → 回首页 → 走 `steps` 到「我的任务」页。

        返回 `(frame, lines)`；某一步找不到词时返回 `(None, [])`。
        """
        if not self.spine.open_app(package):
            self._log("没能把 App 停在首页，放弃打开任务列表。")
            return None, []
        ok, failed = self.spine.walk(self.steps)
        if not ok:
            self._log("没能走到「我的任务」页（卡在「%s」）。" % failed)
            return None, []
        frame, lines = self.spine.wait_page()
        if frame is None:
            self._log("到了「我的任务」页却截不到图。")
        return frame, lines

    def read(self, lines, group=""):
        """一屏 OCR 行 → 任务卡列表。

        `group` 是**上一屏**认到的大类名：滚过一屏之后「研发陪练」这行标题
        已经翻出屏幕，下面那些子科目还得算在它名下。
        """
        found = sm.cards(lines, inherit_group=group)
        self._log("读到 %d 张任务卡：%s"
                  % (len(found), "；".join(card.summary() for card in found) or "无"))
        return found

    def pick(self, found):
        """挑一张要练的卡：已练习最少的，跳过简答题。"""
        card = sm.pick_lightest(found, skip_words=self.skip_words)
        if card is None:
            self._log("没有可点的任务卡（都被跳过或缺按钮）。")
        else:
            self._log("挑中「%s」：%s" % (card.title, card.summary()))
        return card

    def enter(self, card, expect_essay=False):
        """点卡上的「前往答题」，等新页面就绪；返回 `(frame, lines)`。

        `expect_essay`（S22）：这张卡是简答题，点进去是聊天页而不是答题页，
        所以不用“题型标签 + 1/5”校验——那一屏的判据在 `core/essay.py` 里。
        """
        if card is None or card.action is None:
            self._log("这张卡没有「前往答题」按钮，点不了。")
            return None, []
        self._log("点击「%s」的「前往答题」：(%.0f, %.0f)"
                  % (card.label(), card.action[0], card.action[1]))
        if not self.spine.device.tap(card.action, card.title):
            self._log("点击没有成功。")
            return None, []
        frame, lines = self.spine.wait_page()
        if expect_essay:
            self._log("已进入简答题陪练页（聊天页，交给 CDP 逐题作答）。")
            return frame, lines
        kind = sm.quiz_page(lines)
        if kind is None:
            self._log("这一屏不像答题页（没找到题型标签），先不交出去。")
        else:
            self._log("已进入答题页：%s %s/%s"
                      % (kind[0],
                         kind[1] if kind[1] is not None else "?",
                         kind[2] if kind[2] is not None else "?"))
        return frame, lines

    def locate(self, chooser, screens=MAX_SCREENS):
        """在当前屏找一张卡（`chooser(cards) -> card|None`），找不到就往下翻。

        为什么不能“先读全列表再点”：`card.action` 是**这一屏的坐标**，滚过之后
        就失效了。所以边翻边认，认到哪一屏就在那一屏点。都没找到就把列表滚回
        原位（按 `screens` 次下滚就上滚同样次数），下次进来还从同一处看。

        返回 `(card 或 None, frame, lines)`；截图失败 `(None, None, [])`。
        """
        frame, lines = self.spine.wait_page()
        if frame is None:
            return None, None, []
        downs = 0
        group = ""              # 上一屏认到的大类名（跨屏继承给子科目）
        while True:
            found = self.read(lines, group)
            remembered = next((card.group for card in found if card.group), "")
            if remembered:
                group = remembered
            card = chooser(found)
            if card is not None:
                return card, frame, lines
            if downs >= screens:
                break
            frame, lines = self.spine.scroll_page(down=True, frame=frame)
            if frame is None:
                return None, None, []
            downs += 1
        self._log("列表翻到底也没找到要刷的卡（翻了 %d 屏）。" % downs)
        for _ in range(downs):
            _frame, _lines = self.spine.scroll_page(down=False, frame=frame)
            if _frame is None:
                break
            frame = _frame
        return None, frame, lines

    # ------------------------------------------------------------------
    def choose(self, package=None):
        """一条龙：open → read → pick → enter。

        返回 `(card, frame, lines)`；任何一步失败都是 `(card 或 None, None, [])`。
        """
        _frame, lines = self.open(package)
        if not lines:
            return None, None, []
        card = self.pick(self.read(lines))
        if card is None:
            return None, None, []
        frame, after = self.enter(card)
        return card, frame, after
