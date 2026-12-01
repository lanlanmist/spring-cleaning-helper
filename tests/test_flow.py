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

from core import supermode as sm
from core.flow import DEFAULT_MAX_REFRESH, BACK_KEY, SupermodeFlow
from tests.test_dashboard import SHELL, PACKAGE, step_page
from tests.test_spine import build, make_pages
from tests.test_supermode import CardsTest

CFG = {"enabled": True, "package": PACKAGE,
       "steps": [{"find": "学习强行"}, {"find": "信息技术部"},
                 {"find": "我的任务"}],
       "max_refresh": 2}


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
        self.assertIn("超能模式：启动「数智江南」", spine.logs.text())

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
        self.assertIn("App 已自己进了下一张卡", spine.logs.text())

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


class RefreshTest(unittest.TestCase):
    def test_refresh_is_capped_by_config(self):
        flow, spine, _device = build_flow(start=3)
        flow._turn = lambda reason: (None, [])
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


if __name__ == "__main__":
    unittest.main()
