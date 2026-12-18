# -*- coding: utf-8 -*-
"""简答题驱动 `core/essay.py`（S22）：全部离线。

假 CDP 不解析 JS 的语义，只按脚本里的标记认出四段（读状态 / 点右侧按钮 /
写输入框 / 点「下一题」），背后是一张“聊天页”的最小模型：题干逐字出现、
默认语音模式、发送后清空输入框、解析生成完才出现「得分」、点「下一题」换题。

真机的判据来自 `_build/_essay_probe/step1~9`（2026-12-09）；这里测的是流程
与“不重复作答”的守则，不是选择器本身——选择器对不对只能真机验。
"""

import json
import unittest

import core.essay as essay


class FakeClock(object):
    """虚拟时钟：sleep(n) 直接把时间往前推，40s 的超时一瞬间跑完。"""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        return False


class FakePage(object):
    """简答聊天页：一次一题，语音模式起步。

    `failures` > 0 时，发送后的请求服务端报错：气泡下面挂「服务出错，请重试」
    （真机：`has_next` 也随之消失），点它后面的小按钮才重新发送。
    """

    def __init__(self, questions, load_polls=1, answer_polls=1, failures=0):
        self.questions = list(questions)
        self.index = 0
        self.voice = True           # 底部是「按住说话」，右侧是键盘图标
        self.text = ""              # 输入框内容
        self.parsing = False        # 这一次的生成是解析（真机到点会出「得分」）
        self.gen = load_polls > 0   # 题干正逐字出现
        self.gen_left = load_polls
        self.score = False
        self.load_polls = load_polls
        self.answer_polls = answer_polls
        self.sent = []              # 真正发出去的答案
        self.switches = 0           # 点了几次「切到文字」
        self.nexts = 0              # 点了几次「下一题」
        self.blurs = 0              # 收了几次焦点（真机上键盘随之收起）
        self.focuses = 0            # 兜底重写时 focus 了几次
        self.focused = False
        self.failures = failures    # 发送后的前几次请求服务端会报错
        self.err = False            # 气泡下面挂着「服务出错，请重试」
        self.pending_err = False    # 重试后这一次生成也会回到报错
        self.retries = 0            # 点了几次重试按钮

    # ---------------------------------------------------------------- 状态
    @property
    def question(self):
        return "[题目]：" + self.questions[min(self.index, len(self.questions) - 1)]

    def snapshot(self):
        if self.gen:
            self.gen_left -= 1
            if self.gen_left <= 0:
                self.gen = False
                if self.pending_err:
                    self.pending_err = False
                    self.err = True
                elif self.parsing:
                    self.score = True
                    self.parsing = False
        return {
            "route": "#/fxcdpl/chat",
            "q": self.question,
            "has_next": not self.gen and not self.err,
            "gen": self.gen,
            "voice": self.voice,
            "score": self.score,
            "err": self.err,
            "ta_visible": not self.voice,
            "ta": self.text or None,
        }

    # ---------------------------------------------------------------- 动作
    def _start_parse(self):
        self.err = False
        self.gen = True
        self.gen_left = self.answer_polls
        self.parsing = True

    def action(self):
        """右侧那颗按钮：语音模式下是键盘图标，文字模式下是发送键。"""
        if self.voice:
            self.voice = False
            self.switches += 1
            return {"ok": True}
        if not self.text:
            return {"ok": False, "reason": "输入框是空的"}
        self.sent.append(self.text)
        self.text = ""
        if self.failures > 0:
            self.failures -= 1
            self.err = True
            return {"ok": True}
        self._start_parse()
        return {"ok": True}

    def retry(self):
        """点「服务出错，请重试」后面那颗小按钮：同一条答案重新发一次。"""
        if not self.err:
            return {"ok": False, "reason": "没有可见的「服务出错，请重试」"}
        self.retries += 1
        self.err = False
        if self.failures > 0:
            self.failures -= 1
            self.pending_err = True
            self.gen = True
            self.gen_left = self.answer_polls
            self.parsing = False
            return {"ok": True}
        self._start_parse()
        return {"ok": True}

    def fill(self, script):
        self.text = json.loads(script[script.rindex(")(") + 2:-1])
        return {"ok": True, "value": self.text}

    def blur(self):
        """JS_BLUR：收掉焦点，真机上软键盘随之收起。"""
        self.blurs += 1
        self.focused = False
        return {"ok": True, "had": not self.voice}

    def focus(self):
        """JS_FOCUS：只有“值被还原”的兜底路径才该走到这里。"""
        self.focuses += 1
        self.focused = True
        return {"ok": True}

    def next_click(self):
        self.nexts += 1
        self.index += 1
        self.text = ""
        self.score = False
        self.err = False
        self.gen = self.load_polls > 0
        self.gen_left = self.load_polls
        return {"ok": True}


class NoNextPage(FakePage):
    """页面上「下一题」点不动：用来测“同一道题绝不重复作答”。"""

    def next_click(self):
        self.nexts += 1
        return {"ok": False, "reason": "没有可点的「下一题」"}


class FocusOnlyPage(FakePage):
    """只在有焦点时才吃写进来的值：无焦点的赋值被“受控组件”还原成空。

    真机上 van-field 不吃这一口，但别的 H5 框架会——`_fill` 的 focus 兜底
    就是为它留的（`core/essay.py` 的 JS_FOCUS）。
    """

    def fill(self, script):
        text = json.loads(script[script.rindex(")(") + 2:-1])
        if not self.focused:
            return {"ok": True, "value": self.text}
        self.text = text
        return {"ok": True, "value": text}


class FakeCdp(object):
    def __init__(self, page):
        self.page = page
        self.scripts = []

    def evaluate(self, script):
        self.scripts.append(script)
        if "p, h4" in script:
            return json.dumps(self.page.snapshot(), ensure_ascii=False)
        if "服务出错" in script:
            return json.dumps(self.page.retry(), ensure_ascii=False)
        if ".cyui-chat-inputbox-btns" in script:
            return json.dumps(self.page.action(), ensure_ascii=False)
        if "activeElement" in script:
            return json.dumps(self.page.blur(), ensure_ascii=False)
        if "ta.focus()" in script:
            return json.dumps(self.page.focus(), ensure_ascii=False)
        if "HTMLTextAreaElement.prototype" in script:
            return json.dumps(self.page.fill(script), ensure_ascii=False)
        if ".item.right" in script:
            return json.dumps(self.page.next_click(), ensure_ascii=False)
        return ""


class EssayRunnerTest(unittest.TestCase):
    def make(self, page, answerer=None, should_stop=None):
        self.clock = FakeClock()
        self.logs = []
        if answerer is None:
            answerer = lambda question: "风险逐级传导。"      # noqa: E731
        runner = essay.EssayRunner(FakeCdp(page), answerer,
                                   log=self.logs.append, clock=self.clock,
                                   sleep=self.clock.sleep,
                                   should_stop=should_stop)
        return runner, page

    def test_one_question_end_to_end(self):
        runner, page = self.make(FakePage(["请说明风险传导的路径",
                                           "第二题"]))
        got = runner.run_one()
        self.assertEqual(got, ("请说明风险传导的路径", "风险逐级传导。"))
        self.assertEqual(page.sent, ["风险逐级传导。"])
        self.assertEqual(page.switches, 1, "语音 → 文字只点一次")
        self.assertEqual(page.index, 1, "答完立刻点「下一题」")

    def test_text_mode_is_kept_between_questions(self):
        runner, page = self.make(FakePage(["第一题", "第二题"]))
        runner.run_one()
        got = runner.run_one()
        self.assertEqual(got, ("第二题", "风险逐级传导。"))
        self.assertEqual(page.switches, 1, "换题后仍是文字模式，不必再点")

    def test_fill_does_not_keep_the_keyboard_up(self):
        """S22.1：写答案不抢焦点，还要把切模式时页面自己抢的焦点收掉。

        焦点留在输入框上，安卓会顶起软键盘，答题画面下半截被盖住。
        """
        runner, page = self.make(FakePage(["一题"]))
        self.assertEqual(runner.run_one(), ("一题", "风险逐级传导。"))
        self.assertGreaterEqual(page.blurs, 1, "切完文字模式就该收焦点")
        self.assertEqual(page.focuses, 0, "无焦点写得进去，不该走 focus 兜底")
        self.assertIn("软键盘不占屏", "\n".join(self.logs))

    def test_fill_falls_back_to_focus_when_value_is_rejected(self):
        """有的 H5 只认“带焦点敲进去的字”：值被还原时 focus 重写一次。"""
        runner, page = self.make(FocusOnlyPage(["一题"]))
        self.assertEqual(runner.run_one(), ("一题", "风险逐级传导。"))
        self.assertEqual(page.focuses, 1, "只在值被还原时才抢一次焦点")
        self.assertEqual(page.sent, ["风险逐级传导。"])
        self.assertIn("focus 之后重写一次", "\n".join(self.logs))

    def test_waits_until_the_question_is_fully_written(self):
        """题干逐字出现：没写完（还在生成）就问 AI 会拿到半截题。"""
        page = FakePage(["一题一段话"], load_polls=3)
        seen = []

        def answer(question):
            seen.append((question, page.gen))
            return "答案"

        runner, _page = self.make(page, answerer=answer)
        runner.run_one()
        self.assertEqual(seen, [("一题一段话", False)])

    def test_same_question_is_never_answered_twice(self):
        page = NoNextPage(["卡住的一题"])
        asked = []

        def answer(question):
            asked.append(question)
            return "答案"

        runner, _page = self.make(page, answerer=answer)
        self.assertEqual(runner.run_one(), ("卡住的一题", "答案"))
        self.assertIsNone(runner.run_one(), "「下一题」没点动时不要再答一遍")
        self.assertEqual(asked, ["卡住的一题"])
        self.assertEqual(page.sent, ["答案"])

    def test_missing_answerer_skips_the_question(self):
        runner, page = self.make(FakePage(["一题"]))
        runner.answerer = None
        self.assertIsNone(runner.run_one())
        self.assertEqual(page.sent, [])
        self.assertTrue(any("没有可用的 AI 答案来源" in line
                            for line in self.logs))

    def test_stop_before_sending(self):
        runner, page = self.make(FakePage(["一题"]), should_stop=lambda: True)
        self.assertIsNone(runner.run_one())
        self.assertEqual(page.sent, [])

    def test_question_prefix_is_stripped(self):
        runner, _page = self.make(FakePage(["题干正文"]))
        got = runner.run_one()
        self.assertEqual(got[0], "题干正文")

    def test_server_error_is_retried_with_the_button(self):
        """服务端没响应：点气泡下面那颗重试按钮重新发送，不重新写一遍答案。"""
        page = FakePage(["一题", "第二题"], failures=1)
        runner, _page = self.make(page)
        got = runner.run_one()
        self.assertEqual(got, ("一题", "风险逐级传导。"))
        self.assertEqual(page.retries, 1, "点了 1 次重试按钮")
        self.assertEqual(page.sent, ["风险逐级传导。"], "重试是页面重发，不是再写一遍")
        self.assertIn("点重试按钮重新发送", "\n".join(self.logs))

    def test_retry_keeps_going_until_the_server_recovers(self):
        page = FakePage(["一题", "第二题"], failures=2)
        runner, _page = self.make(page)
        self.assertEqual(runner.run_one(), ("一题", "风险逐级传导。"))
        self.assertEqual(page.retries, 2)

    def test_gives_up_after_too_many_server_errors(self):
        page = FakePage(["一题", "第二题"], failures=99)
        runner, _page = self.make(page)
        self.assertIsNone(runner.run_one())
        self.assertEqual(page.retries, essay.ERROR_RETRIES)
        self.assertIn("仍未恢复", "\n".join(self.logs))

    def test_error_left_on_screen_is_retried_then_next_question(self):
        """进来时上一条答案还挂着报错：先点重试把它答出来，再翻到下一题，绝不重答。"""
        page = FakePage(["第一题", "第二题"])
        page.err = True          # 上一轮发出去的那条答案报错了
        page.voice = False       # 已经是文字模式
        runner, _page = self.make(page)
        got = runner.run_one()
        self.assertEqual(got, ("第二题", "风险逐级传导。"))
        self.assertEqual(page.retries, 1)
        self.assertEqual(page.sent, ["风险逐级传导。"], "上一题不再写一遍答案")


if __name__ == "__main__":
    unittest.main()
