# -*- coding: utf-8 -*-
"""超能模式的编排（V4 S7.6）：把 S7.2~S7.4 的三块拼成 `Session` 能调的三个动作。

分工到这一步才齐：

- `core.spine.Spine`：怎么走到某一页（启动、找词、点、等稳定）；
- `core.supermode`：这一页上有什么（词在哪、卡片怎么读、这页是不是答题页）；
- `core.dashboard.Dashboard`：走到「我的任务」页、读卡、挑一张、点「前往答题」；
- **本模块**：把上面三块按运行期节奏串起来，只暴露三个动作给 `Session`：
  `open()`（从桌面走进答题页）、`next_quiz()`（本组结束换一张卡）、
  `refresh()`（页面认不出/取题失败时重进，**有次数上限**）。

答题仍然归 `Session`：本模块只把手机送到答题页，交回一屏 `(frame, lines)`，
不解析题目、不点选项。

两条预算分别记：
- `max_refresh`（配置段里手写，默认 3）：同一次运行里允许“重进”几次。
  断题是偶发，重进太多次说明链路本身坏了，停手交给人看更省时间；
- `MAX_CARDS`：整轮允许进几张卡。换卡不限次会在一张永远「未完成」的卡上
  绕圈——真机上「已练习 0 次」的卡点进去没有题时就是这个形态。
"""

from core import supermode as sm
from core.dashboard import Dashboard
from core.hooks import emit

DEFAULT_MAX_REFRESH = 3        # 与 params.json 里的默认值同口径
MAX_CARDS = 12                 # 一次运行最多进几张卡（防在坏卡上绕圈）
EXIT_WORD = "退出"             # 练习页按返回后弹窗里的那颗按钮
BACK_KEY = ["shell", "input", "keyevent", "4"]


def _positive(value, default):
    """预算值容错：手改成 0/负数/字符串都退回默认值。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


class SupermodeFlow(object):
    """启动 → 步骤链 → 挑卡 → 进答题页；组结束换卡、断题重进。"""

    def __init__(self, spine, config, dashboard=None):
        self.spine = spine
        self.config = sm.normalize_config(config)
        self.steps = tuple(sm.step_words(self.config))
        # 段里没写 package 时用默认包名（`sm.DEFAULT_PACKAGE`），**不**走
        # “当前前台包名”那一层兜底：从桌面起跑时前台是 launcher，真机上
        # `launch_app(None)` 会去 monkey 启动桌面并失败，链路第一步就断。
        # 顺带 `go_home(package=...)` 也才有真包名可比，“退出到桌面立刻停”。
        self.package = self.config.get("package") or sm.DEFAULT_PACKAGE
        self.max_refresh = _positive(self.config.get("max_refresh"),
                                     DEFAULT_MAX_REFRESH)
        self.max_cards = MAX_CARDS
        self.dashboard = (dashboard if dashboard is not None
                          else Dashboard(spine, steps=self.steps))
        self.refreshes = 0         # 已用掉的重进次数
        self.cards = 0             # 已进过的答题页张数
        self._last_card = None     # 刚离开的那张卡（换卡时排除，见 `_pick`）
        # 自动上限（S10）：进卡时读到的“任务目标 / 已练习”，交给 Session 算
        # “本次最多答几题”。读不到就留 None，Session 那边退回手动值。
        self.target = None
        self.practiced = None
        self.quiz_total = None     # 答题页自己写的 `1/5` 里的 5（兜底用）

    # ------------------------------------------------------------------
    # 自动上限（S10）
    # ------------------------------------------------------------------
    def auto_limit(self):
        """超能模式下的答题数量上限；还读不到数字时返回 0。

        优先用卡上的“任务目标 - 已练习”（未答），读不到再退回答题页自己的
        `1/5` 里的总数（刚进来的这一组）。两者都认不出就返回 0，由 Session
        决定退回手动上限还是不限——这里不猜。
        """
        count = sm.auto_limit(self.target, self.practiced)
        if count:
            return count
        return sm.auto_limit(self.quiz_total, 0)

    # ------------------------------------------------------------------
    def _log(self, message):
        emit(self.spine.hooks, "on_log", message)

    # ------------------------------------------------------------------
    # 三个动作
    # ------------------------------------------------------------------
    def open(self):
        """从桌面走进答题页；返回那一屏 `(frame, lines)`，失败 `(None, [])`。"""
        self._log("超能模式：启动「%s」，按「%s」进入答题页。"
                  % (self.config.get("app_name", ""), " → ".join(self.steps)))
        _frame, lines = self.dashboard.open(self.package)
        if not lines:
            self._log("超能模式：没走到「我的任务」页，放弃本次运行。")
            return None, []
        return self._enter_next(lines)

    def next_quiz(self):
        """本组结束：退出当前练习，挑下一张卡。"""
        return self._turn("本组结束")

    def refresh(self):
        """页面认不出/取题失败：重进一次；次数用完就交给人看。"""
        if self.refreshes >= self.max_refresh:
            self._log("超能模式：已重进 %d 次仍取不到题，停止。"
                      % self.refreshes)
            return None, []
        self.refreshes += 1
        self._log("超能模式：第 %d/%d 次重进取题。"
                  % (self.refreshes, self.max_refresh))
        return self._turn("重新取题")

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _turn(self, reason):
        """换一张卡：离开当前练习 → 回仪表盘 → 读卡 → 挑卡 → 点进答题页。

        **先看再按**（S7.7 真机取证）：点「完成」之后 App 会**自己**跳到下一张卡
        的第一题（组结束页的返回栈下面就是新卡的答题页）。这时既不能按返回、
        也不能去仪表盘挑卡——按一次返回只是回到同一张新卡，`read` 读不到卡片，
        整轮就被判成“没有可继续的任务卡”。所以先看一眼：这一屏已经是答题页，
        就直接采纳它。
        """
        if self.cards >= self.max_cards:
            self._log("超能模式：本次已进过 %d 张卡，不再换卡。" % self.cards)
            return None, []
        frame, lines = self.spine.look()
        if self._adopt_new_card(lines):
            return frame, lines
        self._log("超能模式：%s，回仪表盘换一张卡。" % reason)
        _frame, lines = self._leave_quiz()
        if not lines:
            return None, []
        if self._adopt_new_card(lines):
            # 按返回之后 App 才跳的新卡：同一屏，不再去挑卡
            return _frame, lines
        return self._enter_next(lines)

    def _adopt_new_card(self, lines):
        """这一屏若已经是答题页，就当作“App 自己换好了卡”：计一张、直接交回。

        返回是否采纳。`quiz_page` 要求题型标签 + 进度，组结束页（“再来一组”）
        判不出来，所以不会把“还没换卡”的那一屏误认成新卡。
        """
        kind = sm.quiz_page(lines)
        if kind is None:
            return False
        self.cards += 1
        # 这一屏是 App 自己跳过来的新卡：卡上的“目标/已练习”没读到，得把
        # 上一张卡的数字清掉，否则自动上限会拿旧卡算本次题数
        self.target, self.practiced = None, None
        self.quiz_total = kind[2]
        self._log("超能模式：App 已自己进了下一张卡（%s %s/%s），直接用这一屏。"
                  % (kind[0], kind[1], kind[2]))
        return True

    def _leave_quiz(self):
        """离开练习页回到「我的任务」页；返回那页的 `(frame, lines)`。

        已经在仪表盘上就什么都不做——**先看再按**：判分页、组结束页按返回
        都会弹「退出」确认框，多按一次就会退到 App 外面去。
        """
        frame, lines = self.spine.look()
        if frame is None:
            self._log("超能模式：离开练习页时截图失败。")
            return None, []
        if sm.cards(lines):
            return frame, lines
        self._log("超能模式：按一次返回，离开练习页。")
        self.spine.shell(BACK_KEY)
        frame, lines = self.spine.wait_page()
        hit = sm.find_text(lines, EXIT_WORD)
        if hit is None:
            # 没有弹窗说明这一按已经回到列表页（或弹窗没认出来），照常继续
            return frame, lines
        self._log("超能模式：点击弹窗的「%s」。" % EXIT_WORD)
        if not self.spine.device.tap(hit[0], EXIT_WORD):
            self._log("超能模式：点「%s」没成功。" % EXIT_WORD)
            return None, []
        self.spine.wait_stable()
        return self.spine.wait_page()

    def _enter_next(self, lines):
        """当前在「我的任务」页：挑一张卡点进去，返回答题页那一屏。"""
        card = self._pick(self.dashboard.read(lines))
        if card is None:
            return None, []
        self.cards += 1
        self._last_card = card.title
        # 自动上限用这两个数：本次该答的 = 任务目标 - 已练习（再上浮 10%）
        self.target, self.practiced = card.target, card.practiced
        frame, lines = self.dashboard.enter(card)
        if not lines:
            return None, []
        kind = sm.quiz_page(lines)
        if kind is None:
            self._log("超能模式：点进去的这一屏不是答题页，先停在这里。")
            return None, []
        self.quiz_total = kind[2]
        return frame, lines

    def _pick(self, cards):
        """挑卡时跳过刚离开的那一张。

        `Dashboard.pick` 只按“已练习最少”排序，三张卡都「已练习 0 次」时它
        每次都回同一张——真机取证：`next_quiz()` 之后又点回「重点业务」，
        等于没换卡，白按一次返回。全都轮过一遍之后才允许重复，防绕圈的事
        交给 `MAX_CARDS`。
        """
        fresh = [card for card in cards if card.title != self._last_card]
        return self.dashboard.pick(fresh or cards)
