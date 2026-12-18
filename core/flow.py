# -*- coding: utf-8 -*-
"""超能模式的编排（V4 S7.6，S11 改成“按科目清单排队”）。

分工到这一步才齐：

- `core.spine.Spine`：怎么走到某一页（启动、找词、点、等稳定、翻屏）；
- `core.supermode`：这一页上有什么（词在哪、卡片/子科目怎么读、这页是不是
  答题页）；
- `core.dashboard.Dashboard`：走到「我的任务」页、读卡、翻屏找卡、点「前往答题」；
- `core.subjects`：用户写的刷题清单（`[重点业务][研发陪练](LINUX|JAVA|SQL)`）；
- **本模块**：把上面几块按运行期节奏串起来，只暴露五个动作给 `Session`：
  `open()`（从桌面走进答题页）、`next_quiz()`（本组结束，本科目接着答）、
  `next_subject()`（本科目够数了，换下一个科目）、`skip_subject()`（本科目卡在
  一道取不到答案的题上，本次先不碰它）、`refresh()`（页面认不出时重进，**有
  次数上限**）。

答题仍然归 `Session`：本模块只把手机送到答题页，交回一屏 `(frame, lines)`，
不解析题目、不点选项。

S11 的两件事（真机 2026-12-02 取证）：

1. **预算按科目冻结，不再按“进卡”重算**。原先每答完一组（App 一组 5 题）就
   回列表重新点同一张卡，每次点击都会重设一次预算基线，结果 59 题都没碰到
   上限——最后是 `MAX_CARDS` 把它拦下的。现在上限在**进科目时**算一次，
   同一科目的每一组共用它，`token` 只在真的换了科目时才 +1（Session 的基线
   跟着 token 走）。
2. **刷完一个科目不结束**：回任务列表，找清单里下一个没刷够的科目；已达标
   （已练习 ≥ 任务目标）的直接跳过，全都够数才结束。

S12（2026-12-02 用户反馈）：**一道题答不上来不该把整轮拖停**。题目本身残缺、
OCR 乱码这类原因会让 AI 始终读不懂，`AI_ANSWER_MAX_MISS` 一到原先就是整轮
收工。现在 `skip_subject()` 退出练习页、回任务列表，**重进同一个科目**——真机
取证（`_build/s12_live/_verify_reroll.py`，2026-12-02）表明退出再进来 App 会
**重新随机出题**：连着进 4 次 `研发陪练/LINUX` 拿到 4 道完全不同的题，那道读
不懂的题通常不会再出现。所以同科目重进是安全的、且预算继续（`token` 不变，已
答的量不会被重复计算）；只有同一科目连跳 `MAX_SKIPS` 次（说明这科到处都读不
出）才把它记进 `spent`，本次不再进。

两张预算分别记：
- `max_refresh`（配置段里手写，默认 3）：同一次运行里允许“重进”几次；
- `MAX_CARDS`：整轮最多进几张卡，只是防死循环的安全阀。真正的上限是每个
  科目进卡时冻结的预算，跑满就换科目，换完清单里所有科目就收工。

S18（2026-12-03 用户反馈“卡在题目页、像是返回失败”）：组结束时 App 停在
`#/home/dailyAnswerRes` 的「再来一组」结果页，这一屏的**返回键被 H5 当成
「再来一组」**——按下去不是回列表，而是直接进新的一组 1/5；原先 `_leave_quiz`
按完不校验，把这一屏交回 `_turn`，最后读成“读到 0 张任务卡 → 没有要刷的科目”，
20 题就收工。现在结果页改点页面上的「返回」按钮，按完还要确认真的离开了
练习页，没离开就再退一次。

S22（2026-12-09 用户要求）：科目清单分两类——选择题（老流程）与**简答题**
（默认 `[风险传导]`）。简答题点进去是聊天页，`sm.quiz_page()` 永远认不出，
所以这一类的进卡校验不走“题型标签 + 1/5”，改为直接把这一屏交给 `Session`
的 CDP 简答流程（`core/essay.py`）。两类各自排队、选择题优先；简答题还要
`essay_ready`（CDP + 内置浏览器答案来源都在）才排得上，否则连试都不试。
"""

from config import WORD_GROUP_END
from core import appname
from core import subjects as subject_list
from core import supermode as sm
from core.dashboard import Dashboard
from core.hooks import emit

DEFAULT_MAX_REFRESH = 3        # 与 params.json 里的默认值同口径
# 一次运行最多进几张卡：这是**安全阀**，不是业务上限（业务上限是每科目预算）。
# 真机一组 5 题，一个科目刷 88 题就要进 18 张；清单里五个科目全刷 ≈ 60 张，
# 所以留 3 倍余量，正常跑不会碰到它。
MAX_CARDS = 200
EXIT_WORD = "退出"             # 练习页按返回后弹窗里的那颗按钮
BACK_KEY = ["shell", "input", "keyevent", "4"]
# 「再来一组」结果页（`#/home/dailyAnswerRes`）上的回列表按钮（S18）。这一屏
# 的**返回键不是返回**：H5 把它当成「再来一组」，按下去直接进新的一组 1/5。
RESULT_BACK = "返回"
# 最多退几次：结果页按返回键会进新组，得再退一次，两下就够，留一次余量。
LEAVE_TRIES = 3
# 同一科目连跳几次才放弃（S12）：每次“退出再进”App 都会重新随机出题，
# 所以卡一道读不懂的题先重进，重进几次还是读不出才说明这科到处都有问题。
MAX_SKIPS = 3


def _positive(value, default):
    """预算值容错：手改成 0/负数/字符串都退回默认值。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def _num(value):
    """日志用：读不到的数字显示 `?`。"""
    return "?" if value is None else value


class SupermodeFlow(object):
    """启动 → 步骤链 → 按清单挑科目 → 进答题页；够数换科目、断题重进。"""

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
        # 刷题清单（S11）：空清单 = 不筛选，退回“已练习最少”的老规则
        raw = self.config.get("subjects")
        self.subjects_text = raw if isinstance(raw, str) else subject_list.DEFAULT_TEXT
        self.rules = subject_list.parse(self.subjects_text)
        # 简答题清单（S22）：与选择题同一套写法，默认 `[风险传导]`
        raw_essay = self.config.get("essay_subjects")
        self.essay_text = (raw_essay if isinstance(raw_essay, str)
                           else subject_list.DEFAULT_ESSAY_TEXT)
        self.essay_rules = subject_list.parse(self.essay_text, essay=True)
        # 简答题能不能刷：要 CDP 读写聊天页 + 内置浏览器给文本答案，两样都在
        # 才置 True（Session 起跑时设）。False 时简答规则一条都不排。
        self.essay_ready = False
        self.subject_essay = False

        self.refreshes = 0         # 已用掉的重进次数
        self.cards = 0             # 已进过的答题页张数
        self._app_label = None     # 设备侧读到的 App 显示名（读不到就是空串）
        self._last_key = ""        # 刚离开的那张卡（不筛选时换卡要避开它）

        # 当前科目（S11）：`token` 只在换科目时 +1，Session 的预算基线靠它；
        # `budget` 是这一科目本次最多答几题（进科目那一刻冻结）。
        self.token = 0
        self.subject = ""
        self.subject_key = ""
        self.budget = 0
        self.spent = set()         # 本次刷够的科目
        self.done = set()          # 本次确认过“不用刷”的科目（已达标/读不到目标）
        self.visited = []          # 本次刷过的科目（收尾日志）
        self.skipped = []          # 本次因“题取不到答案”跳过的科目（收尾日志）
        self.skips = {}            # 每个科目连跳了几次（到 MAX_SKIPS 才放弃）
        self.target = None
        self.practiced = None
        self.quiz_total = None     # 答题页自己写的 `1/5` 里的 5（兜底用）

    # ------------------------------------------------------------------
    # 自动上限（S10 / S11）
    # ------------------------------------------------------------------
    def auto_limit(self):
        """当前科目本次最多答几题；还没有科目时返回 0。"""
        return self.budget or 0

    # ------------------------------------------------------------------
    def _log(self, message):
        emit(self.spine.hooks, "on_log", message)

    def app_label(self):
        """设备上读到的 App 显示名（S14）；读不到回空串，结果只算一次。"""
        if self._app_label is None:
            adb = getattr(getattr(self.spine, "device", None), "adb", None)
            self._app_label = appname.label_of(adb, self.package)
        return self._app_label

    def _log_subjects(self):
        """起跑时把清单念一遍：配错了不用等跑完才发现。"""
        if self.rules:
            self._log("超能模式：选择题只刷 %s。" % subject_list.summary(self.rules))
        elif self.subjects_text:
            self._log("超能模式：选择题清单认不出（%s），这一类不筛选。"
                      % self.subjects_text)
        else:
            self._log("超能模式：选择题清单为空，这一类按“已练习最少”挑卡。")
        if self.essay_rules and self.essay_ready:
            self._log("超能模式：简答题只刷 %s。"
                      % subject_list.summary(self.essay_rules))
        elif self.essay_rules:
            self._log("超能模式：简答题清单是 %s，但这次没接上 CDP / 内置浏览器，"
                      "不刷简答题。" % subject_list.summary(self.essay_rules))

    # ------------------------------------------------------------------
    # 五个动作
    # ------------------------------------------------------------------
    def open(self):
        """从桌面走进答题页；返回那一屏 `(frame, lines)`，失败 `(None, [])`。"""
        # 念包名，顺带念设备上读到的显示名（S13/S14）：App 是按包名启动的，名字
        # 从设备的资源表里查，**不写死**——换个单位装的 App、包名和名字都会跟着变；
        # 设备不给（没 unzip、还没跑过这个包…）就只念包名。
        name = self.app_label()
        self._log("超能模式：启动%s，按「%s」进入答题页。"
                  % ("「%s」（%s）" % (name, self.package) if name
                     else " App（%s）" % self.package,
                     " → ".join(self.steps)))
        self._log_subjects()
        _frame, lines = self.dashboard.open(self.package)
        if not lines:
            self._log("超能模式：没走到「我的任务」页，放弃本次运行。")
            return None, []
        return self._enter_next(lines)

    def next_quiz(self):
        """本组结束、本科目还有余量：留在本科目接着答下一组。"""
        # 这一组答完了＝进度在走，卡题计数清零（免得长科目被几次偶发卡题拉黑）
        if self.subject_key:
            self.skips.pop(self.subject_key, None)
        return self._turn("本组结束", prefer=self.subject_key)

    def next_subject(self):
        """本科目够数了：回任务列表，找清单里下一个没刷够的科目。"""
        self._drop_current("「%s」本科目够数了（本次上限 %d 题）。"
                           % (self.subject, self.budget))
        return self._restart_queue()

    def skip_subject(self):
        """本科目卡在一道取不到答案的题上（S12）：退出去，再进来一次。

        真机取证（2026-12-02，`_build/s12_live/_verify_reroll.py`）：退出答题页
        再进来，App 会**重新随机出题**——连着进 4 次 `研发陪练/LINUX` 拿到 4 道
        完全不同的题。所以同科目重进是安全的，那道读不懂的题通常不会再出现。
        据此：

        - 默认**重进同一科目**（`prefer`）：预算照旧冻结（`token` 不变），已经
          答掉的量不会被重复计算；
        - 同一科目连跳 `MAX_SKIPS` 次（这科到处都读不出）才记进 `spent`，本次
          不再进——回去也只是白跑一趟；
        - `skipped` 只用来写收尾日志。
        """
        key = self.subject_key
        if key:
            if self.subject not in self.skipped:
                self.skipped.append(self.subject)
            times = self.skips.get(key, 0) + 1
            self.skips[key] = times
            if times >= MAX_SKIPS:
                self.spent.add(key)
                key = None
                self._log("超能模式：「%s」连续 %d 次取不到答案，"
                          "本次不再进这个科目。" % (self.subject, times))
            else:
                self._log("超能模式：「%s」有题取不到答案，退出去重进一次"
                          "（App 会重新随机出题，第 %d/%d 次）。"
                          % (self.subject, times, MAX_SKIPS))
        return self._restart_queue(key)

    def _restart_queue(self, prefer=None):
        """回「我的任务」页，按清单**重新评估**每张卡；返回新答题页那一屏。

        `prefer` 是“优先重进这一科”（卡题重进用）；不给就按清单顺序挑下一个。
        """
        if self.cards >= self.max_cards:
            self._log("超能模式：本次已进过 %d 张卡，不再换科目。" % self.cards)
            return None, []
        self._log("超能模式：回任务列表，按清单重新评估各科目。")
        _frame, lines = self._leave_quiz()
        if not lines:
            return None, []
        return self._enter_next(lines, prefer)

    def refresh(self):
        """页面认不出/取题失败：重进一次；次数用完就交给人看。"""
        if self.refreshes >= self.max_refresh:
            self._log("超能模式：已重进 %d 次仍取不到题，停止。"
                      % self.refreshes)
            return None, []
        self.refreshes += 1
        self._log("超能模式：第 %d/%d 次重进取题。"
                  % (self.refreshes, self.max_refresh))
        return self._turn("重新取题", prefer=self.subject_key)

    # ------------------------------------------------------------------
    # 内部：科目与预算
    # ------------------------------------------------------------------
    def _drop_current(self, done_note):
        """当前科目本次不再进；`done_note` 说明原因（够数 / 卡题）。"""
        if not self.subject_key:
            return
        self.spent.add(self.subject_key)
        self._log("超能模式：" + done_note)

    def _begin(self, card):
        """进入一个科目：换科目才算新预算（同一科目换组不重算）。"""
        key = self._key(card)
        if key != self.subject_key:
            self.subject_key = key
            self.subject = card.label()
            self.token += 1
            self.budget = sm.auto_limit(card.target, card.practiced)
            self.visited.append(self.subject)
            if self.budget:
                self._log("超能模式：「%s」任务目标 %s%s / 已练习 %s，"
                          "本次最多答 %d 题。"
                          % (self.subject, _num(card.target),
                             "（按完成率反推）" if card.inferred else "",
                             _num(card.practiced), self.budget))
            else:
                self._log("超能模式：「%s」读不到任务目标，进卡后按本组题数补算。"
                          % self.subject)
        # 题目类型跟着卡走：简答题的页在 `_enter_next` 里不走答题页那一套
        self.subject_essay = bool(getattr(card, "essay", False))
        self.target, self.practiced = card.target, card.practiced
        self._last_key = key

    @property
    def essay_active(self):
        """当前科目是不是简答题（`Session` 据此分流到 CDP 问答流程）。"""
        return bool(self.subject_essay)

    def _needs(self, card):
        """这张卡还要不要刷：已达标/读不到目标就跳过（跳过一次记一次日志）。"""
        key = self._key(card)
        if key in self.spent or key in self.done:
            return False
        if card.finished:
            # 达标有三条证据（已练习≥目标 / 完成率≥100% / 超目标>0）：真机上
            # 表头被 OCR 并格时前两条里的数字可能缺一个，后两条还能兜住。
            self.done.add(key)
            self._log("超能模式：「%s」已达标（%s），跳过。"
                      % (card.label(), card.finish_note()))
            return False
        if card.target is None:
            self.done.add(key)
            if card.aggregate:
                # 只拿到大科目的汇总：完成率按“已完成小科目数 / 总科目数”算，
                # 已练习是各小科目题数累加，两者相除没有意义（S20）。宁可跳过。
                self._log("超能模式：「%s」只有科目维度汇总（完成率 = 已完成小科目数"
                          " / 小科目总数），换不出题目目标，跳过。" % card.label())
            else:
                self._log("超能模式：「%s」读不到任务目标，跳过。" % card.label())
            return False
        return True

    @staticmethod
    def _key(card):
        return ("%s/%s" % (card.group, card.title)) if card.group else card.title

    @staticmethod
    def _canonical(card, rule):
        """按清单把卡的大类名归位：子科目归到清单写的大类，顶级卡不带大类。

        OCR 会把大类名切碎（真机读到过 `?/LINUX`、页面标题「我的任务」也可能
        被当成大类名）。拿这个脏名字做去重键，同一张卡下次读到干净的
        「研发陪练/LINUX」就成了另一张卡，预算会被重算一遍——这正是 S11 要
        根治的“刷超”。
        """
        if subject_list.norm(card.title) == subject_list.norm(rule.name):
            card.group = ""
        else:
            card.group = rule.name
        return card

    def _choose(self, cards, prefer=None):
        """按清单顺序挑第一张要刷的卡；`prefer` 给的科目优先（本科目继续）。

        选择题清单先排、简答后排（S22）：同一张卡同时被两类清单写到时按
        选择题处理，不会因为两个页面的判据不同而反复横跳。简答题没接上
        CDP / 内置浏览器时（`essay_ready` 为假）整队跳过。
        """
        pool = [card for card in cards if card.action is not None]
        if prefer:
            for card in pool:
                if self._key(card) == prefer and self._needs(card):
                    # 重进同一科：题型沿用当前科目（换组不换类型）
                    card.essay = self.subject_essay
                    return card
        if not self.rules:
            # 选择题清单为空 = 这一类不筛选，走老规则挑“已练习最少”。清单里写到
            # 的简答卡不参与这一档：它们要进的是聊天页，当选择题点进去必然失败。
            legacy = [card for card in pool if not self._essay_match(card)]
            if legacy:
                return self._legacy_pick(legacy)
        rules = list(self.rules)
        if self.essay_ready:
            rules += list(self.essay_rules)
        for rule in rules:
            for card in pool:
                if not rule.matches(card.title, card.group):
                    continue
                self._canonical(card, rule)
                card.essay = rule.essay
                if self._needs(card):
                    return card
        return None

    def _essay_match(self, card):
        """这张卡是不是简答题清单里写的那一类。"""
        return any(rule.matches(card.title, card.group)
                   for rule in self.essay_rules)

    def _legacy_pick(self, pool):
        """清单为空时的老规则：已练习最少的卡，跳过刚离开的那张。

        这一档**不按目标筛**（与 S10 一致）：清单空 = 用户不筛选，那就照老样子
        把“练得最少”的那张推上来；预算仍由 `auto_limit` 卡着，不会无限刷。
        """
        fresh = [card for card in pool
                 if self._key(card) != self._last_key
                 and self._key(card) not in self.spent]
        picked = self.dashboard.pick(fresh or pool)
        if picked is not None:
            # 老规则只挑选择题卡：卡对象会跨轮复用，上一轮标成简答的残值要擦掉
            picked.essay = False
        return picked

    # ------------------------------------------------------------------
    # 内部：导航
    # ------------------------------------------------------------------
    def _turn(self, reason, prefer=None):
        """换一屏答题页：先看再按，认不出就去列表挑卡。

        **先看再按**（S7.7 真机取证）：点「完成」之后 App 会**自己**跳到下一组
        的第一题。这时既不能按返回、也不能去仪表盘挑卡——按一次返回只是回到
        同一张卡，`read` 读不到卡片，整轮就被判成“没有可继续的任务卡”。所以
        先看一眼：这一屏已经是答题页，就直接采纳它（预算不重算，还是这个科目）。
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
        return self._enter_next(lines, prefer=prefer)

    def _adopt_new_card(self, lines):
        """这一屏若已经是答题页，就当作“App 自己换好了组”：计一张、直接交回。

        返回是否采纳。`quiz_page` 要求题型标签 + 进度，组结束页（“本组答完”）
        判不出来，所以不会把“还没换卡”的那一屏误认成新卡。

        **不动预算**：这一屏多半还是同一个科目的下一组（S11）；真的跳到别的
        科目也只有几题，科目级预算照样把它兜住。
        """
        kind = sm.quiz_page(lines)
        if kind is None:
            return False
        self.cards += 1
        self.quiz_total = kind[2]
        self._log("超能模式：App 已自己进了下一组（%s %s/%s）%s继续。"
                  % (kind[0], kind[1], kind[2],
                     "，科目「%s」" % self.subject if self.subject else ""))
        return True

    def _leave_quiz(self):
        """离开练习页回到「我的任务」页；返回那页的 `(frame, lines)`。

        三种屏的返回行为（S18 真机 2026-12-03 取证）：

        - 答题页、判分页：按一次返回直接回列表；
        - **「再来一组」结果页**（`#/home/dailyAnswerRes`）：返回键被 H5 当成
          「再来一组」，按下去不进列表、而是**跳进新的一组 1/5**——这一屏要点
          的是页面上的「返回」按钮，不是返回键。

        所以先看是哪一屏：结果页点「返回」，其它练习页按一次返回、撞上「退出」
        确认框才点它。按完**必须确认真的离开了练习页**（不在答题页、也不在
        结果页），没离开就再退一次——`LEAVE_TRIES` 次都不行就把这一屏交回
        `_turn`，让它去列表挑卡，别在这里判“没有任务卡了”提前收工。
        """
        frame, lines = self.spine.look()
        if frame is None:
            self._log("超能模式：离开练习页时截图失败。")
            return None, []
        for attempt in range(LEAVE_TRIES):
            if sm.cards(lines):
                return frame, lines
            if self._result_page(lines):
                self._log("超能模式：这是「%s」结果页，点「%s」回列表"
                          "（返回键在这里等于「再来一组」）。"
                          % (WORD_GROUP_END, RESULT_BACK))
                pos, _text = sm.find_text(lines, RESULT_BACK)
                if not self.spine.device.tap(pos, RESULT_BACK):
                    self._log("超能模式：点「%s」没成功。" % RESULT_BACK)
                    return None, []
                frame, lines = self.spine.wait_page()
            else:
                self._log("超能模式：按一次返回，离开练习页。")
                self.spine.shell(BACK_KEY)
                frame, lines = self.spine.wait_page()
                if sm.quiz_page(lines) is not None:
                    # 这一按没退出去，反而进了新的一组：下一轮从新题页再退
                    self._log("超能模式：这一按被当成「%s」，进了新的一组，再退一次。"
                              % WORD_GROUP_END)
                    continue
                hit = sm.find_text(lines, EXIT_WORD)
                if hit is not None:
                    self._log("超能模式：点击弹窗的「%s」。" % EXIT_WORD)
                    if not self.spine.device.tap(hit[0], EXIT_WORD):
                        self._log("超能模式：点「%s」没成功。" % EXIT_WORD)
                        return None, []
                    self.spine.wait_stable()
                    frame, lines = self.spine.wait_page()
            if not self._still_in_quiz(lines):
                return frame, lines
            if attempt + 1 < LEAVE_TRIES:
                self._log("超能模式：还停在练习页，再退一次。")
        return frame, lines

    @staticmethod
    def _result_page(lines):
        """这一屏是不是「再来一组」结果页：组结束词 + 回列表的「返回」按钮。"""
        if sm.find_text(lines, WORD_GROUP_END) is None:
            return False
        return sm.find_text(lines, RESULT_BACK) is not None

    def _still_in_quiz(self, lines):
        """还在练习页吗：答题页（题型 + 进度）、「再来一组」结果页，或简答聊天页。"""
        if sm.quiz_page(lines) is not None or self._result_page(lines):
            return True
        # S22：简答聊天页没有题型标签也没有 1/5，按它自己的特征认
        return self.subject_essay and sm.essay_page(lines)


    def _enter_next(self, lines, prefer=None):
        """当前在「我的任务」页：按清单挑一个科目点进去，返回答题页那一屏。"""
        card, _frame, lines = self.dashboard.locate(
            lambda cards: self._choose(cards, prefer))
        if card is None:
            notes = []
            if self.visited:
                notes.append("本次刷过：%s" % "、".join(self.visited))
            if self.skipped:
                notes.append("卡题跳过：%s" % "、".join(self.skipped))
            self._log("超能模式：没有要刷的科目了%s，本次运行结束。"
                      % ("（%s）" % "；".join(notes) if notes else ""))
            return None, []
        self.cards += 1
        self._begin(card)
        frame, lines = self.dashboard.enter(card,
                                           expect_essay=self.subject_essay)
        if not lines:
            return None, []
        if self.subject_essay:
            # 简答题点进去是聊天页：没有题型标签与 1/5，交给 Session 的 CDP
            # 流程一题一题作答；预算已经按卡上的任务目标冻结好了
            self._log("超能模式：进入简答题「%s」，用 CDP 逐题作答。" % self.subject)
            if not self.budget:
                self.budget = sm.auto_limit(card.target, 0)
                if self.budget:
                    self._log("超能模式：「%s」按任务目标算上限 %d 题。"
                              % (self.subject, self.budget))
            return frame, lines
        kind = sm.quiz_page(lines)
        if kind is None:
            self._log("超能模式：点进去的这一屏不是答题页，先停在这里。")
            return None, []
        self.quiz_total = kind[2]
        if not self.budget:
            # 卡上没读到任务目标：退回答题页自己的 `1/5`，至少别放着不限
            self.budget = sm.auto_limit(self.quiz_total, 0)
            if self.budget:
                self._log("超能模式：「%s」按本组 %s 题算上限 %d 题。"
                          % (self.subject, self.quiz_total, self.budget))
        return frame, lines
