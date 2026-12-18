# -*- coding: utf-8 -*-
"""仪表盘下钻 `core/dashboard.py`（S7.3）：走链 → 读卡 → 挑卡 → 点「前往答题」。

页面用 `tests.test_spine` 里那套 `ScriptedDevice`（按页号吐帧、tap 时换页）：
首页(0) → 学习强行(1) → 信息技术部(2) → 我的任务(3) → 答题页(4)，每点一次
往下走一页，正好对上 `TASK_STEPS` 三步加最后那次「前往答题」。

「我的任务」页的 OCR 行直接用 `test_supermode.CardsTest` 里那 39 行真机夹具。
"""

import unittest

from core import supermode as sm
from core.dashboard import TASK_STEPS, Dashboard
from tests.test_spine import build, make_pages
from tests.test_supermode import CardsTest

FOCUS = ("  mCurrentFocus=Window{1 u0 com.jnbank.jnsg/"
         "com.jnbank.jnsg.activity.page.LoadZipActivity}")
SHELL = {"shell dumpsys window displays": FOCUS}
PACKAGE = "com.jnbank.jnsg"


def home_pages():
    """首页 → 学习强行 → 部门 → 我的任务 → 答题页，五页。"""
    cards = CardsTest().lines()
    return make_pages([
        (20, [(bx(180, 340, 520, 390), "存贷款实况"),
              (bx(150, 800, 260, 850), "待办事项"),
              (bx(300, 1300, 520, 1390), "学习强行")]),
        (40, [(bx(80, 400, 300, 490), "信息技术部"),
              (bx(400, 430, 620, 480), "学习强行")]),
        (60, [(bx(400, 430, 620, 480), "信息技术部(6)"),
              (bx(520, 530, 640, 580), "我的任务")]),
        (80, cards),
        (100, [(bx(300, 340, 460, 392), "1单选题"),
               (bx(900, 340, 1020, 392), "1/5")]),
    ])


def bx(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def step_page(device):
    """每点一次往下走一页，模拟真机上的页面推进。"""
    device.index = min(len(device.pages) - 1, device.index + 1)


class OpenTest(unittest.TestCase):
    def test_walks_three_steps_to_task_page(self):
        spine, device = build(home_pages(), on_tap=step_page, steps_shell=SHELL)
        dashboard = Dashboard(spine)
        _frame, lines = dashboard.open(PACKAGE)
        self.assertTrue(lines)
        self.assertEqual([name for name, _pos in device.taps],
                         ["学习强行", "信息技术部", "我的任务"])
        self.assertEqual(len(sm.cards(lines)), 3)

    def test_missing_step_reports_and_gives_up(self):
        pages = home_pages()[:2]          # 只有首页与学习强行页，点不到部门
        spine, _device = build(pages, steps_shell=SHELL)
        dashboard = Dashboard(spine)
        frame, lines = dashboard.open(PACKAGE)
        self.assertIsNone(frame)
        self.assertEqual(lines, [])
        self.assertIn("没能走到「我的任务」页", "\n".join(spine.logs.lines))

    def test_open_app_is_called_before_walking(self):
        """启动不等于回首页：open 里必须先 open_app 把页面归位。"""
        spine, _device = build(home_pages(), on_tap=step_page, steps_shell=SHELL)
        called = []
        original = spine.open_app

        def spy(package=None):
            called.append(package)
            return original(package)

        spine.open_app = spy
        Dashboard(spine).open(PACKAGE)
        self.assertEqual(called, [PACKAGE])


class PickTest(unittest.TestCase):
    def setUp(self):
        self.pages = home_pages()
        self.spine, self.device = build(self.pages, on_tap=step_page,
                                        steps_shell=SHELL)
        self.dashboard = Dashboard(self.spine)
        self.lines = self.pages[3]["lines"]

    def test_picks_fewest_practiced_choice_task(self):
        card = self.dashboard.pick(self.dashboard.read(self.lines))
        self.assertEqual(card.title, "重点业务")
        self.assertEqual(card.practiced, 65)

    def test_skip_words_can_drop_more(self):
        dashboard = Dashboard(self.spine, skip_words=("风险传导", "重点业务"))
        card = dashboard.pick(dashboard.read(self.lines))
        self.assertEqual(card.title, "科技法规")

    def test_all_skipped_returns_none(self):
        dashboard = Dashboard(self.spine, skip_words=("风险传导", "重点业务", "科技法规"))
        self.assertIsNone(dashboard.pick(dashboard.read(self.lines)))
        self.assertIn("没有可点的任务卡", "\n".join(self.spine.logs.lines))


class EnterTest(unittest.TestCase):
    def test_enter_taps_the_button_and_waits(self):
        spine, device = build(home_pages(), on_tap=step_page, steps_shell=SHELL)
        dashboard = Dashboard(spine)
        _frame, lines = dashboard.open(PACKAGE)
        card = dashboard.pick(dashboard.read(lines))
        before = len(device.taps)
        frame, after = dashboard.enter(card)
        self.assertIsNotNone(frame)
        self.assertEqual(device.taps[before][0], "重点业务")
        self.assertEqual(device.taps[before][1], (914.0, 1231.0))
        self.assertIn("1单选题", " ".join(text for _box, text in after))

    def test_enter_without_card(self):
        spine, _device = build(home_pages(), steps_shell=SHELL)
        dashboard = Dashboard(spine)
        frame, lines = dashboard.enter(None)
        self.assertIsNone(frame)
        self.assertEqual(lines, [])
        self.assertIn("点不了", "\n".join(spine.logs.lines))

    def test_enter_logs_the_quiz_kind(self):
        spine, _device = build(home_pages(), on_tap=step_page, steps_shell=SHELL)
        dashboard = Dashboard(spine)
        _frame, lines = dashboard.open(PACKAGE)
        dashboard.enter(dashboard.pick(dashboard.read(lines)))
        self.assertIn("已进入答题页：单选题 1/5", "\n".join(spine.logs.lines))

    def test_enter_warns_when_it_does_not_look_like_a_quiz(self):
        """点完没落到答题页就别交出去——否则后面会在任务页上乱点选项。"""
        spine, _device = build(home_pages()[:4], steps_shell=SHELL)   # 停在任务页
        dashboard = Dashboard(spine)
        card = sm.Card(title="重点业务", y=1231, action=(914.0, 1231.0))
        dashboard.enter(card)
        self.assertIn("不像答题页", "\n".join(spine.logs.lines))

    def test_enter_essay_card_does_not_demand_a_quiz_page(self):
        """S22：简答题点进去是聊天页，没有题型标签也不该判“不像答题页”。"""
        chat = [(bx(300, 120, 800, 180), "风险传导陪练"),
                (bx(600, 2900, 900, 2960), "按住说话")]
        pages = home_pages()
        pages[-1] = make_pages([(100, chat)])[0]
        spine, _device = build(pages, on_tap=step_page, steps_shell=SHELL)
        dashboard = Dashboard(spine)
        dashboard.open(PACKAGE)                    # 先走到「我的任务」页
        card = sm.Card(title="风险传导", y=1231, action=(914.0, 1231.0))
        frame, lines = dashboard.enter(card, expect_essay=True)
        self.assertIsNotNone(frame)
        self.assertEqual(chat, lines)
        self.assertIn("已进入简答题陪练页", "\n".join(spine.logs.lines))
        self.assertNotIn("不像答题页", "\n".join(spine.logs.lines))


class LocateTest(unittest.TestCase):
    """S11：找卡要能翻屏——坐标只对当前这一屏有效，认到哪屏就在哪屏点。"""

    def cards_changed(self):
        return CardsTest().lines()

    def test_finds_the_card_on_the_next_screen(self):
        pages = make_pages([(20, [(bx(40, 40, 200, 80), "前一屏")]),
                            (200, self.cards_changed())])
        spine, device = build(pages, steps_shell=SHELL)
        card, frame, lines = Dashboard(spine).locate(
            lambda found: next((c for c in found if c.title == "科技法规"),
                               None))
        self.assertIsNotNone(card)
        self.assertIsNotNone(frame)
        self.assertEqual(device.scrolls, ["down"])
        self.assertEqual(card.action, (913.0, 1606.0),
                         "坐标要取自它所在的那一屏")

    def test_scrolls_back_when_nothing_matches(self):
        pages = make_pages([(20, self.cards_changed()),
                            (200, [(bx(40, 40, 200, 80), "后一屏")])])
        spine, device = build(pages, steps_shell=SHELL)
        card, _frame, _lines = Dashboard(spine).locate(lambda found: None,
                                                       screens=1)
        self.assertIsNone(card)
        self.assertEqual(device.scrolls, ["down", "up"],
                         "没找到就把列表滚回原位，下次进来还从同一处看")
        self.assertIn("列表翻到底也没找到要刷的卡", "\n".join(spine.logs.lines))

    def test_screenshot_failure_is_reported(self):
        spine, device = build(home_pages(), steps_shell=SHELL)
        device.fail_caps = True
        card, frame, lines = Dashboard(spine).locate(lambda found: None)
        self.assertIsNone(card)
        self.assertIsNone(frame)
        self.assertEqual(lines, [])


class ChooseTest(unittest.TestCase):
    def test_full_chain_lands_on_quiz_page(self):
        spine, device = build(home_pages(), on_tap=step_page, steps_shell=SHELL)
        card, frame, lines = Dashboard(spine).choose(PACKAGE)
        self.assertEqual(card.title, "重点业务")
        self.assertIsNotNone(frame)
        self.assertIn("1单选题", " ".join(text for _box, text in lines))
        self.assertEqual([name for name, _pos in device.taps],
                         ["学习强行", "信息技术部", "我的任务", "重点业务"])
        log = "\n".join(spine.logs.lines)
        self.assertIn("挑中「重点业务」", log)
        self.assertIn("前往答题", log)

    def test_chain_gives_up_when_no_task_page(self):
        spine, _device = build(home_pages()[:2], steps_shell=SHELL)
        card, frame, lines = Dashboard(spine).choose(PACKAGE)
        self.assertIsNone(card)
        self.assertIsNone(frame)
        self.assertEqual(lines, [])

    def test_default_steps_are_the_three_real_ones(self):
        self.assertEqual(TASK_STEPS, ("学习强行", "信息技术部", "我的任务"))


if __name__ == "__main__":
    unittest.main()
