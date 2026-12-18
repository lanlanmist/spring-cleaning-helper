# -*- coding: utf-8 -*-
"""超能模式编排 `core/flow.py`（S7.6）：进答题页、换卡、重进。

页面用 `tests.test_spine` 的 `ScriptedDevice`（按页号吐帧、tap 时换页），
卡片用 `test_supermode.CardsTest` 那 39 行真机夹具。整条链是：

    0 首页 → 1 学习强行 → 2 部门 → 3 我的任务 → 4 答题页
    返回 → 5 「退出」弹窗 → 点退出 → 6 我的任务 → 7 答题页

「返回」不会自己换页（真机上才会弹窗），所以把 `input keyevent 4` 也接到
同一个换页函数上：这一步是**测试代替手机**，不是被测逻辑。
"""

import unittest
from unittest import mock

from core import supermode as sm
from core.flow import (DEFAULT_MAX_REFRESH, BACK_KEY, MAX_SKIPS,
                       SupermodeFlow)
from tests.test_dashboard import SHELL, PACKAGE, step_page
from tests.test_spine import build, make_pages
from tests.test_supermode import (AggregateDimension20261204Test,
                                  CardsTest, GroupCardsTest,
                                  InferredTarget20261203Test,
                                  LiveCards20261202Test)

CFG = {"enabled": True, "package": PACKAGE,
       "steps": [{"find": "学习强行"}, {"find": "信息技术部"},
                 {"find": "我的任务"}],
       "max_refresh": 2,
       # 老用例走“不筛选”那条路（S11 的空清单 = 已练习最少）；按清单挑科目
       # 由 `SubjectTest` 另测，两边互不干扰
       "subjects": ""}


def bx(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def flow_pages():
    """八页：首页 → 三步 → 问答 → 弹窗 → 回到列表 → 新答题页。"""
    cards = CardsTest().lines()
    quiz = [(bx(300, 340, 460, 392), "1单选题"),
            (bx(900, 340, 1020, 392), "1/5")]
    return make_pages([
        (20, [(bx(180, 340, 520, 390), "存贷款实况"),
              (bx(150, 800, 260, 850), "待办事项"),
              (bx(300, 1300, 520, 1390), "学习强行")]),
        (40, [(bx(80, 400, 300, 490), "信息技术部")]),
        (60, [(bx(400, 430, 620, 480), "信息技术部(6)"),
              (bx(520, 530, 640, 580), "我的任务")]),
        (80, cards),
        (100, quiz),
        (120, [(bx(360, 1260, 470, 1310), "取消"),
               (bx(600, 1260, 720, 1310), "退出")]),
        (140, cards),
        (160, quiz),
    ])


# 组结束页：只有“本组完成 + 再来一组”，没有题型标签也没有 `1/5`——
# 这正是 `Session` 判到 `group_end` 时手机上的那一屏。
END_LINES = [(bx(300, 700, 780, 760), "本组答题已完成"),
             (bx(380, 1900, 700, 1970), "再来一组")]


def flow_pages_with_end():
    """答题页之后再插一屏组结束页（亮度 110，不能与其它页撞帧）。

    `next_quiz()` 的真实入口是这一屏，不是答题页：拿答题页当起点会把
    “App 自己换卡”那条路测成“按返回换卡”。
    """
    pages = flow_pages()
    pages.insert(5, make_pages([(110, END_LINES)])[0])
    return pages


def finish_group(device):
    """模拟“答完一组”：手机从答题页走到组结束页（真机上是点「完成」）。"""
    device.index += 1


def build_flow(pages=None, start=0, config=None):
    """返回 (flow, spine, device)；返回键与点击都推进一页。"""
    pages = pages if pages is not None else flow_pages()
    spine, device = build(pages, start=start, on_tap=step_page,
                          steps_shell=SHELL)
    backs = []
    inner = spine._shell

    def shell(args):
        if list(args) == list(BACK_KEY):
            backs.append(1)
            step_page(device)
            return ""
        return inner(args)

    spine._shell = shell
    spine.backs = backs
    # 不能用 `config or CFG`：空段 `{}` 是**合法输入**（什么都没配），
    # 会被 `or` 当成“没传”而回落到默认段，测不出默认值兜底
    return SupermodeFlow(spine, CFG if config is None else config), spine, device


def tap_names(device):
    return [name for name, _pos in device.taps]


class OpenTest(unittest.TestCase):
    def test_walks_the_chain_and_lands_on_quiz(self):
        flow, spine, device = build_flow()
        frame, lines = flow.open()
        self.assertIsNotNone(frame)
        self.assertIn("1单选题", " ".join(text for _box, text in lines))
        self.assertEqual(tap_names(device),
                         ["学习强行", "信息技术部", "我的任务", "重点业务"])
        self.assertEqual(1, flow.cards)
        # S13：起跑日志念包名（写死的应用名已去掉）
        self.assertIn("超能模式：启动 App（%s）" % flow.package,
                      spine.logs.text())
        self.assertIn("按「学习强行 → 信息技术部 → 我的任务」进入答题页",
                      spine.logs.text())

    def test_logs_the_app_name_when_the_device_gives_it(self):
        """S14：设备侧读得到名字，就在包名前面把名字也念出来。"""
        flow, spine, _device = build_flow()
        with mock.patch("core.flow.appname.label_of",
                        return_value="某某学习系统"):
            flow.open()
        self.assertIn("启动「某某学习系统」（%s）" % flow.package,
                      spine.logs.text())

    def test_gives_up_when_task_page_is_missing(self):
        flow, spine, _device = build_flow(flow_pages()[:2])
        frame, lines = flow.open()
        self.assertIsNone(frame)
        self.assertEqual([], lines)
        self.assertIn("没走到「我的任务」页", spine.logs.text())

    def test_landing_page_that_is_not_a_quiz_is_refused(self):
        """点「前往答题」却停在另一页列表上：不交出去，否则会在列表上点选项。"""
        pages = flow_pages()[:4] + make_pages([(100, CardsTest().lines())])
        flow, spine, _device = build_flow(pages)
        frame, lines = flow.open()
        self.assertIsNone(frame)
        self.assertEqual([], lines)
        self.assertIn("不是答题页", spine.logs.text())


class NextQuizTest(unittest.TestCase):
    def test_leaves_by_back_and_exit_button(self):
        flow, spine, device = build_flow(flow_pages_with_end())
        flow.open()
        finish_group(device)             # 答完一组，手机停在组结束页
        before = len(device.taps)
        frame, lines = flow.next_quiz()
        self.assertIsNotNone(frame)
        self.assertIn("1单选题", " ".join(text for _box, text in lines))
        # 返回只按一次，弹窗上点的是「退出」而不是「取消」
        self.assertEqual(1, len(spine.backs))
        self.assertEqual(tap_names(device)[before], "退出")
        self.assertEqual(2, flow.cards)
        self.assertIn("本组结束，回仪表盘换一张卡", spine.logs.text())

    def test_adopts_the_card_the_app_jumped_to(self):
        """点「完成」后 App 自己进了下一张卡：不按返回、不挑卡，直接用这一屏。

        真机取证（S7.7）：组结束页的返回栈下面就是新卡的答题页，多按一次
        返回会回到同一张新卡，`read` 读不到卡片，整轮被判成“没有任务卡”。
        """
        flow, spine, device = build_flow(start=4)   # 已经站在答题页上
        frame, lines = flow.next_quiz()
        self.assertIsNotNone(frame)
        self.assertEqual(0, len(spine.backs), "已在答题页就别再按返回")
        self.assertEqual([], tap_names(device), "也别再去仪表盘挑卡")
        self.assertEqual(1, flow.cards)
        self.assertIn("App 已自己进了下一组", spine.logs.text())

    def test_does_not_reenter_the_card_just_left(self):
        """换卡要真的换一张：三张卡都 0 次时 `pick` 会一直回同一张。"""
        flow, _spine, device = build_flow(flow_pages_with_end())
        flow.open()
        finish_group(device)
        flow.next_quiz()
        self.assertEqual("科技法规", tap_names(device)[-1])

    def test_when_already_on_dashboard_no_back_is_pressed(self):
        flow, spine, device = build_flow(start=3)
        frame, lines = flow.next_quiz()
        self.assertIsNotNone(frame)
        self.assertEqual(0, len(spine.backs))
        self.assertEqual(tap_names(device), ["重点业务"])
        self.assertIn("前往答题", spine.logs.text())

    def test_card_budget_stops_turning(self):
        flow, spine, _device = build_flow(start=3)
        flow.max_cards = 0
        frame, lines = flow.next_quiz()
        self.assertIsNone(frame)
        self.assertEqual([], lines)
        self.assertIn("不再换卡", spine.logs.text())

    def test_tap_failure_is_reported(self):
        flow, spine, device = build_flow(start=3)
        device.tap_ok = False            # 「前往答题」点不动
        frame, lines = flow.next_quiz()
        self.assertIsNone(frame)
        self.assertEqual([], lines)


# ======================================================================
# S18：组结束的「再来一组」结果页（2026-12-03 真机取证）
# ======================================================================
# 真机上组结束落在 `#/home/dailyAnswerRes`：正文「本次答对题目数 / 正确率 /
# 错题数」，下面两颗按钮「返回」「再来一组」。这一屏的返回键被 H5 当成
# 「再来一组」——直接进新的一组 1/5，自动化随后读到 0 张任务卡、误判收工。
RESULT_LINES = [(bx(300, 700, 780, 760), "本次答对题目数"),
                (bx(300, 780, 780, 840), "正确率：60.00%"),
                (bx(300, 1900, 620, 1970), "返回"),
                (bx(700, 1900, 1010, 1970), "再来一组")]


class ResultPageTest(unittest.TestCase):
    """组结束结果页：点「返回」按钮回列表；返回键只会进新的一组。"""

    def test_result_page_uses_the_back_button_not_the_key(self):
        quiz = [(bx(300, 340, 460, 392), "1单选题"),
                (bx(900, 340, 1020, 392), "1/5")]
        pages = make_pages([(110, RESULT_LINES),
                            (80, CardsTest().lines()),
                            (160, quiz)])
        flow, spine, device = build_flow(pages)
        frame, lines = flow.next_quiz()
        self.assertIsNotNone(frame)
        self.assertEqual(0, len(spine.backs), "结果页不能按返回键")
        self.assertEqual(["返回", "重点业务"], tap_names(device))
        self.assertEqual(1, flow.cards)
        self.assertIn("结果页，点「返回」回列表", spine.logs.text())

    def test_a_back_that_enters_a_new_group_is_undone(self):
        """返回键被当成「再来一组」进了新题页：再退一次，别把新题当列表读。"""
        quiz = [(bx(300, 340, 460, 392), "1单选题"),
                (bx(900, 340, 1020, 392), "1/5")]
        pages = make_pages([(110, END_LINES),      # 组结束页（没有「返回」按钮）
                            (130, quiz),           # 返回键 → 新的一组 1/5
                            (80, CardsTest().lines()),
                            (160, quiz)])
        flow, spine, device = build_flow(pages)
        frame, lines = flow.next_quiz()
        self.assertIsNotNone(frame)
        self.assertEqual(2, len(spine.backs), "进了新题页后再退一次")
        self.assertEqual("重点业务", tap_names(device)[-1])
        self.assertIn("进了新的一组，再退一次", spine.logs.text())


class InferredTargetFlowTest(unittest.TestCase):
    """目标格漏读、靠完成率反推出来的卡，不能再被判“读不到任务目标”。"""

    def test_an_inferred_target_is_not_skipped(self):
        pages = flow_pages()
        pages[3] = make_pages([(80, InferredTarget20261203Test().lines())])[0]
        flow, spine, device = build_flow(pages)
        frame, lines = flow.open()
        self.assertIsNotNone(frame)
        self.assertEqual("科技法规", flow.subject)
        self.assertNotIn("读不到任务目标", spine.logs.text())
        self.assertIn("任务目标 50（按完成率反推） / 已练习 16", spine.logs.text())
        self.assertEqual("科技法规", tap_names(device)[-1])


class AggregateDimensionFlowTest(unittest.TestCase):
    """大科目汇总换不出题目目标：跳过时要单独记一句原因，不能混成“读不到目标”。"""

    def test_subject_level_card_is_skipped_with_its_own_reason(self):
        flow, spine, device = build_flow(flow_pages())
        card = sm.cards(AggregateDimension20261204Test().lines())[0]
        self.assertFalse(flow._needs(card))
        self.assertIn("只有科目维度汇总", spine.logs.text())
        self.assertIn("科技法规", spine.logs.text())
        self.assertNotIn("读不到任务目标", spine.logs.text())
        self.assertEqual([], tap_names(device), "跳过就不该再点任何东西")


class RefreshTest(unittest.TestCase):
    def test_refresh_is_capped_by_config(self):
        flow, spine, _device = build_flow(start=3)
        flow._turn = lambda reason, prefer=None: (None, [])
        self.assertEqual(2, flow.max_refresh)
        for _ in range(2):
            flow.refresh()
        self.assertEqual(2, flow.refreshes)
        self.assertIsNone(flow.refresh()[0])
        self.assertEqual(2, flow.refreshes)
        self.assertIn("已重进 2 次仍取不到题", spine.logs.text())

    def test_refresh_logs_which_attempt(self):
        flow, spine, _device = build_flow()
        flow.open()
        flow.refresh()
        self.assertIn("第 1/2 次重进取题", spine.logs.text())
        self.assertEqual(1, flow.refreshes)

    def test_bad_budget_falls_back_to_default(self):
        for bad in ("abc", 0, -3, None):
            flow, _spine, _device = build_flow(
                start=3, config=dict(CFG, max_refresh=bad))
            self.assertEqual(DEFAULT_MAX_REFRESH, flow.max_refresh, bad)


class ConfigTest(unittest.TestCase):
    def test_steps_and_package_come_from_the_segment(self):
        flow, _spine, _device = build_flow(
            start=3, config=dict(CFG, package="com.demo.app",
                                 steps=["首页", "我的任务"]))
        self.assertEqual(("首页", "我的任务"), flow.steps)
        self.assertEqual("com.demo.app", flow.package)

    def test_empty_segment_uses_default_steps_and_package(self):
        """空段：步骤链与包名都回默认——包名不能留成 None。

        `None` 会一路传到 `launch_app()` 的“当前前台包名”兜底，从桌面起跑时
        前台是 launcher，真机上第一步就失败（见 `sm.DEFAULT_PACKAGE` 的注释）。
        """
        flow, _spine, _device = build_flow(start=3, config={})
        self.assertEqual(("学习强行", "信息技术部", "我的任务"), flow.steps)
        self.assertEqual(sm.DEFAULT_PACKAGE, flow.package)


# ======================================================================
# S11：科目清单 + 按科目冻结的预算（2026-12-02 真机取证）
# ======================================================================
# 那一屏的形状见 `tests.test_supermode.GroupCardsTest`：科技法规 42/50（没达标）
# +「研发陪练」大类下的单行式子科目（`LINUX  0 / 60 题  ...  前往答题>`）。

# 清单：只刷科技法规，研发陪练里只刷 LINUX / JAVA（VUE 不碰）
S11_CFG = dict(CFG, subjects="[科技法规][研发陪练](LINUX|JAVA)")
QUIZ = [(bx(300, 340, 460, 392), "1单选题"),
        (bx(900, 340, 1020, 392), "1/5")]
EXIT_DIALOG = [(bx(360, 1260, 470, 1310), "取消"),
               (bx(600, 1260, 720, 1310), "退出")]


def s11_lines(practiced=42):
    return GroupCardsTest().lines(practiced)


def s11_pages():
    """首页 → 三步 → 我的任务（S11 卡）→ 答题页 → 退出弹窗 → 列表 → 答题页。"""
    return flow_pages()[:3] + make_pages([
        (80, s11_lines()),
        (100, QUIZ),
        (120, EXIT_DIALOG),
        (140, s11_lines()),
        (160, QUIZ),
    ])


class SubjectTest(unittest.TestCase):
    """按清单挑科目、预算进科目时冻结、够数换下一个。"""

    def test_budget_is_frozen_when_entering_the_subject(self):
        """科技法规 50/42：未答 8 题上浮 10% = 9 题——不是整科 50 也不是 55。"""
        flow, spine, device = build_flow(s11_pages(), config=S11_CFG)
        frame, _lines = flow.open()
        self.assertIsNotNone(frame)
        self.assertEqual("科技法规", tap_names(device)[-1])
        self.assertEqual(1, flow.token)
        self.assertEqual(9, flow.auto_limit())
        self.assertIn("「科技法规」任务目标 50 / 已练习 42，本次最多答 9 题",
                      spine.logs.text())

    def test_same_subject_next_group_keeps_the_budget(self):
        """App 自己进了下一组：卡数 +1，但 token 与预算都不动（S11 的核心）。"""
        flow, _spine, _device = build_flow(s11_pages(), config=S11_CFG)
        flow.open()
        flow.next_quiz()
        self.assertEqual(1, flow.token)
        self.assertEqual(9, flow.auto_limit())
        self.assertEqual(2, flow.cards)

    def test_next_subject_goes_back_and_takes_the_next_one(self):
        """科技法规够了：返回列表，进「研发陪练」下的 LINUX。"""
        flow, spine, device = build_flow(s11_pages(), config=S11_CFG)
        flow.open()
        before = len(device.taps)
        frame, _lines = flow.next_subject()
        self.assertIsNotNone(frame)
        self.assertEqual("研发陪练/LINUX", flow.subject)
        self.assertEqual(2, flow.token)
        self.assertEqual(66, flow.auto_limit(), "60 题上浮 10% = 66")
        self.assertEqual({"科技法规"}, flow.spent)
        self.assertEqual("退出", tap_names(device)[before])
        self.assertEqual("LINUX", tap_names(device)[-1])
        self.assertIn("「研发陪练/LINUX」任务目标 60 / 已练习 0", spine.logs.text())

    def test_choice_follows_the_list_and_skips_finished(self):
        flow, _spine, _device = build_flow(start=3, config=S11_CFG)
        found = sm.cards(s11_lines(practiced=42))
        self.assertEqual("科技法规", flow._choose(found).label())
        flow.spent.add("科技法规")
        self.assertEqual("研发陪练/LINUX", flow._choose(found).label())
        flow.spent.add("研发陪练/LINUX")
        self.assertEqual("研发陪练/JAVA", flow._choose(found).label(),
                         "VUE 不在清单里，不该被挑中")

    def test_subject_already_on_target_is_skipped(self):
        flow, spine, _device = build_flow(start=3, config=S11_CFG)
        picked = flow._choose(sm.cards(s11_lines(practiced="92")))
        self.assertEqual("研发陪练/LINUX", picked.label())
        # S15：达标日志把三条证据都写出来，省得下回再猜“凭什么叫达标”
        self.assertIn("「科技法规」已达标（已练习 92 / 目标 50，完成率 184.0%），跳过",
                      spine.logs.text())

    def test_over_target_card_is_skipped_with_its_evidence(self):
        """S15：重点业务 50/56（112%）不该再进。

        旧实现把并了格的表头读成“目标 56 / 已练习 ?”，只靠“已练习≥目标”
        判达标，于是这张超额 6 题的卡又被选去刷了一遍（用户 2026-12-02 反馈）。
        """
        flow, spine, _device = build_flow(
            start=3, config=dict(CFG, subjects="[重点业务]"))
        found = sm.cards(LiveCards20261202Test().lines())
        self.assertIsNone(flow._choose(found))
        self.assertIn("「重点业务」已达标（已练习 56 / 目标 50，完成率 112.0%），跳过",
                      spine.logs.text())

    def test_group_without_children_takes_every_subject(self):
        flow, _spine, _device = build_flow(
            start=3, config=dict(CFG, subjects="[研发陪练]"))
        self.assertEqual("研发陪练/LINUX",
                         flow._choose(sm.cards(s11_lines())).label())

    def test_list_is_announced_at_start(self):
        flow, spine, _device = build_flow(start=3, config=S11_CFG)
        flow._log_subjects()
        self.assertIn("超能模式：选择题只刷 [科技法规]、[研发陪练](LINUX|JAVA)。",
                      spine.logs.text())

    def test_unknown_subject_ends_with_a_summary(self):
        flow, spine, _device = build_flow(
            s11_pages(), config=dict(CFG, subjects="[不存在的科目]"))
        frame, lines = flow.open()
        self.assertIsNone(frame)
        self.assertEqual([], lines)
        self.assertIn("没有要刷的科目了", spine.logs.text())


class EssaySubjectTest(unittest.TestCase):
    """S22：选择题与简答题两张清单。

    简答题卡点进去是聊天页（没有题型标签、没有 `1/5`），所以两件事必须成立：
    排队时排在选择题之后，且只有 `essay_ready`（CDP + 内置浏览器都接上）才排。
    """

    def make(self, config=None):
        flow, spine, device = build_flow(config=config or ESSAY_CFG)
        return flow, spine, device

    def test_choice_rules_run_before_essay(self):
        flow, _spine, _dev = self.make()
        flow.essay_ready = True
        picked = flow._choose([essay_card(), essay_card("科技法规")])
        self.assertEqual("科技法规", picked.title)
        self.assertFalse(picked.essay)

    def test_essay_is_picked_once_the_choice_subjects_are_spent(self):
        flow, _spine, _dev = self.make()
        flow.essay_ready = True
        flow.spent.add("科技法规")
        picked = flow._choose([essay_card(), essay_card("科技法规")])
        self.assertEqual("风险传导", picked.title)
        self.assertTrue(picked.essay)

    def test_essay_rules_are_ignored_when_nothing_is_wired(self):
        """没接上 CDP / 内置浏览器：宁可一道简答都不答，也不进错页面。"""
        flow, _spine, _dev = self.make(
            dict(CFG, subjects="", essay_subjects="[风险传导]"))
        flow.essay_ready = False
        self.assertIsNone(flow._choose([essay_card()]))

    def test_essay_card_turns_the_flow_into_essay_mode(self):
        flow, _spine, _dev = self.make()
        flow.essay_ready = True
        flow.spent.add("科技法规")
        card = flow._choose([essay_card(target=30)])
        flow._begin(card)
        self.assertTrue(flow.essay_active)
        self.assertEqual(sm.auto_limit(30, 0), flow.budget)

    def test_choice_card_keeps_essay_mode_off(self):
        flow, _spine, _dev = self.make()
        flow.essay_ready = True
        flow._begin(flow._choose([essay_card("科技法规")]))
        self.assertFalse(flow.essay_active)

    def test_default_essay_list_is_risk_transmission(self):
        flow, _spine, _dev = self.make(dict(CFG))
        self.assertEqual("[风险传导]", flow.essay_text)
        self.assertEqual(["风险传导"], [rule.name for rule in flow.essay_rules])

    def test_chat_page_only_counts_as_inside_for_essay_subjects(self):
        flow, _spine, _dev = self.make()
        lines = [(bx(600, 2900, 900, 2960), "按住说话")]
        flow.subject_essay = True
        self.assertTrue(flow._still_in_quiz(lines))
        flow.subject_essay = False
        self.assertFalse(flow._still_in_quiz(lines))

    def test_entering_an_essay_card_skips_the_quiz_page_check(self):
        chat = [(bx(300, 120, 800, 180), "风险传导陪练"),
                (bx(60, 700, 900, 760), "[题目]：请说明风险传导的路径"),
                (bx(600, 2900, 900, 2960), "按住说话")]
        flow, spine, _dev = self.make()
        flow.essay_ready = True
        flow.spent.add("科技法规")
        flow.dashboard = FakeDashboard([essay_card(target=20)], chat)
        frame, lines = flow._enter_next(None)
        self.assertIsNone(frame)
        self.assertEqual(chat, lines)
        self.assertTrue(flow.essay_active)
        self.assertEqual([("风险传导", True)], flow.dashboard.entered)
        self.assertEqual(sm.auto_limit(20, 0), flow.budget)
        self.assertIn("进入简答题", spine.logs.text())


def essay_card(title="风险传导", target=10, practiced=0, group=""):
    return sm.Card(title=title, y=1000.0, action=(900.0, 1000.0),
                   target=target, practiced=practiced, group=group)


# 两张清单：选择题只刷科技法规，简答题只有风险传导
ESSAY_CFG = dict(CFG, subjects="[科技法规]", essay_subjects="[风险传导]")


class FakeDashboard(object):
    """只回答两件事：挑哪张卡、点进去看到哪一屏（简答测试不碰真截图）。"""

    def __init__(self, cards, lines):
        self.cards = cards
        self.lines = lines
        self.entered = []

    def locate(self, choose):
        return choose(self.cards), None, self.lines

    def enter(self, card, expect_essay=False):
        self.entered.append((card.label(), bool(expect_essay)))
        return None, self.lines


class DirtyGroupTest(unittest.TestCase):
    """真机取证：同一张卡在不同屏读到的大类名不一样，去重键必须稳定。

    滚到「研发陪练」那一屏时，OCR 曾把大类名切成半个词（读到过 `?/LINUX`），
    下次再读又变成干净的 `研发陪练/LINUX`。要是拿脏名字当去重键，同一张卡
    会被当成两张、预算重算一遍——S11 要根治的“刷超”就回来了。
    """

    @staticmethod
    def _rows(min_y=1075, group="研发陪练"):
        return [(cx, cy, group if text == "研发陪练" else text)
                for cx, cy, text in GroupCardsTest.ROWS if cy >= min_y]

    def _lines(self, min_y=1075, group="研发陪练"):
        return [(bx(cx - 10, cy - 5, cx + 10, cy + 5), text)
                for cx, cy, text in self._rows(min_y, group)]

    def test_card_without_any_group_is_named_after_the_list(self):
        """大类名整行没读到时，子科目照样按清单归位。"""
        flow, _spine, _device = build_flow(start=3, config=S11_CFG)
        card = flow._choose(sm.cards(self._lines()))
        self.assertEqual("研发陪练/LINUX", card.label())

    def test_dirty_group_still_matches_by_name(self):
        """大类名被切成一个字（真机的 `?/LINUX`）：名字对就算是这一科。"""
        flow, _spine, _device = build_flow(start=3, config=S11_CFG)
        card = flow._choose(sm.cards(self._lines(min_y=700, group="研")))
        self.assertEqual("研发陪练/LINUX", card.label())

    def test_same_card_under_two_readings_keeps_one_budget(self):
        flow, _spine, _device = build_flow(start=3, config=S11_CFG)
        flow._begin(flow._choose(sm.cards(self._lines(min_y=700, group="研"))))
        flow._begin(flow._choose(sm.cards(s11_lines(practiced=92))))
        self.assertEqual(1, flow.token, "同一张卡不能算两次预算")
        self.assertEqual(66, flow.auto_limit(), "60 题上浮 10% = 66")


def s12_pages(skips=MAX_SKIPS):
    """列表 → 答题页 →「退出」弹窗 → 列表 → 答题页…（够跳 `skips` 次）。

    真机上“退出再进”是同一个科目，所以每轮都回到同一张卡；亮度只能用来
    区分帧，按 10 递增排到 170 就够三次。
    """
    pages = [(80, s11_lines()), (90, QUIZ)]
    level = 100
    for _ in range(skips):
        pages += [(level, EXIT_DIALOG), (level + 10, s11_lines()),
                  (level + 20, QUIZ)]
        level += 30
    return flow_pages()[:3] + make_pages(pages)


class SkipSubjectTest(unittest.TestCase):
    """S12：一道题取不到答案，退出再进一次——App 会重新随机出题。

    真机取证（`_build/s12_live/_verify_reroll.py`，2026-12-02）：连着进 4 次
    `研发陪练/LINUX` 拿到 4 道完全不同的题。所以卡题后**重进同一科目**是正解，
    不该把它拉黑；只有同一科连跳 `MAX_SKIPS` 次才放弃。
    """

    def test_skipping_reenters_the_same_subject(self):
        flow, spine, device = build_flow(s12_pages(1), config=S11_CFG)
        flow.open()
        self.assertEqual("科技法规", flow.subject)
        before = len(device.taps)
        frame, _lines = flow.skip_subject()
        self.assertIsNotNone(frame)
        self.assertEqual("科技法规", flow.subject, "重进的是同一科")
        self.assertEqual(1, flow.token, "同一科不换预算基线")
        self.assertEqual(9, flow.auto_limit(), "预算还是进科目时冻结的 9 题")
        self.assertEqual(set(), flow.spent, "跳过不等于这一科不能再进")
        self.assertEqual({"科技法规": 1}, flow.skips)
        self.assertEqual(["科技法规"], flow.skipped)
        self.assertEqual("退出", tap_names(device)[before])
        self.assertEqual("科技法规", tap_names(device)[-1])
        text = spine.logs.text()
        self.assertIn("超能模式：「科技法规」有题取不到答案，退出去重进一次"
                      "（App 会重新随机出题，第 1/%d 次）。" % MAX_SKIPS, text)
        self.assertIn("超能模式：回任务列表，按清单重新评估各科目。", text)

    def test_gives_up_only_after_the_skip_cap(self):
        """同一科连跳到头：这科到处都读不出，才记进 spent 改刷别的科目。"""
        flow, spine, _device = build_flow(s12_pages(), config=S11_CFG)
        flow.open()
        flow.skip_subject()
        flow.skip_subject()
        self.assertEqual("科技法规", flow.subject)
        self.assertEqual(set(), flow.spent)
        frame, _lines = flow.skip_subject()
        self.assertIsNotNone(frame)
        self.assertEqual("研发陪练/LINUX", flow.subject, "放弃后按清单换下一科")
        self.assertEqual({"科技法规"}, flow.spent)
        self.assertEqual(2, flow.token)
        self.assertEqual(MAX_SKIPS, flow.skips["科技法规"])
        self.assertIn("超能模式：「科技法规」连续 %d 次取不到答案，"
                      "本次不再进这个科目。" % MAX_SKIPS, spine.logs.text())

    def test_a_finished_group_clears_the_skip_counter(self):
        """答完一组＝进度在走：偶发一次卡题不该把长科目攒到被拉黑。"""
        flow, _spine, _device = build_flow(s11_pages(), config=S11_CFG)
        flow.open()
        flow.skips["科技法规"] = MAX_SKIPS - 1
        flow.next_quiz()
        self.assertNotIn("科技法规", flow.skips)

    def test_skip_before_any_subject_is_harmless(self):
        """还没进科目就被叫去跳过（不该发生，但不能产生「」这样的空名日志）。"""
        flow, spine, _device = build_flow(start=3, config=S11_CFG)
        flow.skip_subject()
        self.assertEqual(set(), flow.spent)
        self.assertEqual([], flow.skipped)
        self.assertEqual({}, flow.skips)
        self.assertNotIn("「」", spine.logs.text())

    def test_no_subject_left_ends_the_run(self):
        """清单里只剩被放弃的那一科：没别的可刷，收工并说明跳过了谁。"""
        flow, spine, _device = build_flow(
            s12_pages(), config=dict(CFG, subjects="[科技法规]"))
        flow.open()
        for _ in range(MAX_SKIPS - 1):
            flow.skip_subject()
        frame, lines = flow.skip_subject()
        self.assertIsNone(frame)
        self.assertEqual([], lines)
        text = spine.logs.text()
        self.assertIn("超能模式：没有要刷的科目了", text)
        self.assertIn("卡题跳过：科技法规", text)


if __name__ == "__main__":
    unittest.main()
