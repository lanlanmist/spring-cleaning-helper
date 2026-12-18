# -*- coding: utf-8 -*-
"""BrowserAnswerSource（S6b）：一问一答的编排层，全部离线。

假的 browser 给出"一串 Probe"，假时钟让 0.3s 轮询瞬间跑完，于是可以精确摆出
真机上那几种容易读错的时序：

- 正常：先停止键、再吐字、最后稳定；
- 上一轮的回复还挂在页面上（发送键已可用）——不能拿它当新答案；
- 页面一直不吐新回复——宁可交白卷，也不能把上一题答案再答一遍；
- 上一轮还在生成就点了发送——先等它静下来；
- 发送失败、被要求停止、探针抛异常。
"""

import unittest

from config import AI_RETRY_TIP, AUTO_AI_WAIT_S, DEFAULT_ESSAY_PROMPT
from core.answer import pagejs
from core.answer.source import (BrowserAnswerSource, EssayAnswerSource,
                                clean_essay)
from core.answer.wait import Probe

OPTIONS = {"A": {"text": "封装"}, "B": {"text": "继承"},
           "C": {"text": "多态"}, "D": {"text": "重载"}}


class Cfg:
    """RunConfig 的最小替身：这几个字段是本模块唯一读的。"""

    def __init__(self, prompt="请给出答案。", ai_wait_ms=15000,
                 delay_auto=False, essay_prompt=""):
        self.prompt = prompt
        self.ai_wait_ms = ai_wait_ms
        self.delay_auto = delay_auto
        self.essay_prompt = essay_prompt


class FakeClock:
    """虚拟时钟：sleep(n) 直接把时间往前推，轮询不必真等。"""

    def __init__(self, stop_after=None):
        self.now = 0.0
        self._stop_after = stop_after

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        if self._stop_after is not None and self.now >= self._stop_after:
            return True
        return False


class FakeBrowser:
    """按顺序吐 Probe；列表空了就重复最后一个，模拟"页面停在那儿不动"。"""

    def __init__(self, probes, reply="", send="clicked", probe_error=None):
        self._probes = list(probes)
        self._last = self._probes[0] if self._probes else Probe()
        self.reply = reply
        self.send_result = send
        self.sent = []
        self.probe_calls = 0
        self._probe_error = probe_error

    def probe(self):
        self.probe_calls += 1
        if self._probe_error is not None:
            raise self._probe_error
        if self._probes:
            self._last = self._probes.pop(0)
        return self._last

    def send_text(self, text):
        self.sent.append(text)
        return self.send_result

    def read_reply(self):
        return self.reply


def idle():
    return Probe(has_stop=False, text="", send_enabled=True)


def generating():
    return Probe(has_stop=True, text="", send_enabled=False)


def answer(text):
    return Probe(has_stop=False, text=text, send_enabled=True)


class SourceTestCase(unittest.TestCase):
    def make(self, probes, reply="", send="clicked", cfg=None, clock=None,
             logs=None, probe_error=None, should_stop=None, fatal=None):
        browser = FakeBrowser(probes, reply=reply, send=send,
                              probe_error=probe_error)
        clock = clock or FakeClock()
        logs = logs if logs is not None else []
        source = BrowserAnswerSource(browser, cfg or Cfg(), clock=clock,
                                     sleep=clock.sleep, log=logs.append,
                                     should_stop=should_stop, fatal=fatal)
        return source, browser, logs


class SimpleFlowTest(SourceTestCase):
    def test_normal_answer(self):
        source, browser, logs = self.make([
            idle(), generating(), generating(),
            answer("答案是 B"), answer("答案是 B"), answer("答案是 B"),
            answer("答案是 B"),
        ])
        self.assertEqual(source("下列哪个是面向对象的特征？", OPTIONS), "B")
        self.assertTrue(browser.sent)
        self.assertTrue(any("提取到答案：B" in line for line in logs))

    def test_multi_choice_question_keeps_all_letters(self):
        source, _browser, _logs = self.make([
            idle(), generating(),
            answer("正确答案：A、C"), answer("正确答案：A、C"),
            answer("正确答案：A、C"),
        ])
        self.assertEqual(source("（多选题）以下哪些属于封装的好处？", OPTIONS),
                         "AC")

    def test_timeout_uses_partial_text(self):
        """文本一直在长（永远不静默）→ 到上限，按部分结果提纯。"""
        growing = [Probe(False, "最终答案：D" + "啊" * i, True)
                   for i in range(40)]
        source, _browser, logs = self.make([idle(), generating()] + growing,
                                          cfg=Cfg(ai_wait_ms=3000))
        self.assertEqual(source("题干", OPTIONS), "D")
        self.assertTrue(any("到上限" in line for line in logs))

    def test_unusable_reply_returns_none(self):
        source, _browser, logs = self.make([
            idle(), generating(),
            answer("这道题需要结合上下文分析"),
        ])
        self.assertIsNone(source("题干", OPTIONS))
        self.assertTrue(any("没有可用答案" in line for line in logs))

    def test_empty_options_short_circuits(self):
        source, browser, _logs = self.make([idle()])
        self.assertIsNone(source("题干", {}))
        self.assertEqual(browser.sent, [])

    def test_options_as_plain_strings(self):
        """选项也可能是 `{letter: "文本"}`（工具/脚本里常见），拼题面不能崩。"""
        source, browser, _logs = self.make(
            [idle(), generating()] + [answer("答案：B")] * 4)
        self.assertEqual(source("题干", {"A": "封装", "B": "继承"}), "B")
        self.assertEqual(browser.sent[0].splitlines()[2], "A. 封装")

    def test_empty_reply_is_not_treated_as_stable(self):
        """回复一直是空文本（首包未到 / 本题没答）：不能当稳定，要等到上限。"""
        source, _browser, logs = self.make(
            [idle(), generating()] + [Probe(False, "", True)] * 200,
            cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertTrue(any("没有可用答案" in line for line in logs))

    def test_placeholder_text_is_not_taken_as_answer(self):
        """文心一言的首包是“信息整理中”，网络等待期文本停滞，不能当最终答案。"""
        source, _browser, logs = self.make(
            [idle()] + [answer("信息整理中")] * 6 + [answer("答案是 B")] * 8)
        self.assertEqual(source("题干", OPTIONS), "B")
        self.assertFalse(any("信息整理中" in line and "没有可用答案" in line
                             for line in logs))

    def test_short_reply_with_letter_is_stable(self):
        """短回复只要带选项字母就认：答案本身可能就是一个字母。"""
        source, _browser, _logs = self.make([idle()] + [answer("B")] * 8)
        self.assertEqual(source("题干", OPTIONS), "B")

    def test_short_reply_without_letter_is_placeholder(self):
        """短且不带任何选项字母的文本一律当占位词，不当答案。"""
        source, _browser, logs = self.make(
            [idle()] + [answer("正在搜索")] * 400, cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertTrue(any("没有可用答案" in line for line in logs))


class OldReplyGuardTest(SourceTestCase):
    def test_old_reply_is_not_taken_for_new_answer(self):
        """上一题答案是 A，页面上仍挂着它：必须等新回复，不能直接答 A。"""
        source, _browser, _logs = self.make(
            [idle()] + [answer("上一题的答案：A")] * 5
            + [answer("本题答案：C")] * 6,
            reply="上一题的答案：A")
        self.assertEqual(source("题干", OPTIONS), "C")

    def test_no_new_reply_gives_up_without_answering(self):
        """整轮都没看到新文本：超时也不能把旧答案再答一遍。"""
        source, _browser, logs = self.make(
            [idle()] + [answer("上一题的答案：A")] * 400,
            reply="上一题的答案：A", cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertTrue(any("没等到新回复" in line for line in logs))

    def test_send_disabled_does_not_block_stability(self):
        """发送键在空输入框上是禁用的，不能因此每题都白等到超时。"""
        source, _browser, logs = self.make([
            idle(),
            Probe(has_stop=False, text="", send_enabled=False),
            Probe(has_stop=False, text="答案：C", send_enabled=False),
            Probe(has_stop=False, text="答案：C", send_enabled=False),
            Probe(has_stop=False, text="答案：C", send_enabled=False),
        ])
        self.assertEqual(source("题干", OPTIONS), "C")
        self.assertTrue(any("稳定" in line for line in logs))

    def test_empty_baseline_skips_guard(self):
        """页面上还没有任何回复（第一题）：不设闸，正常判稳定。"""
        source, _browser, _logs = self.make([
            idle(), generating(),
            answer("答案：A"), answer("答案：A"), answer("答案：A"),
        ], reply="")
        self.assertEqual(source("题干", OPTIONS), "A")


class SameAnswerTwiceTest(SourceTestCase):
    """连续两题答案相同（都答 A）：新回复与上一题一字不差，也必须认。

    真机 2026-11-27 整组回归的实际事故：第 3 题答 A、第 4 题答案也是 A，
    豆包发出后 1 秒就回了 "答案：A"，但新回复的文本与页面上挂着的上一题
    答复完全相同，被判成"没等到新回复"，重试三次后停机。

    可靠的凭据是助手消息的**条数**：新回复会多出一条，文本却可能不变。
    """

    def test_same_text_new_message_is_accepted(self):
        source, _browser, logs = self.make([
            # 发送前：页面上挂着上一题的 "答案：A"（助手消息共 3 条）
            Probe(False, "答案：A", True, 3),
            # 发出后新消息出现（第 4 条），还在生成
            Probe(True, "答案：A", False, 4),
            # 生成结束：文本与上一题一样，但条数变了
            Probe(False, "答案：A", True, 4),
            Probe(False, "答案：A", True, 4),
            Probe(False, "答案：A", True, 4),
        ], reply="答案：A")
        self.assertEqual(source("题干", OPTIONS), "A")
        self.assertFalse(any("没等到新回复" in line for line in logs))

    def test_same_text_without_new_message_still_gives_up(self):
        """条数一直没变：文本再像也不能当新答案（不设闸也不能白答旧题）。"""
        source, _browser, logs = self.make(
            [Probe(False, "答案：A", True, 3)] * 400,
            reply="答案：A", cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertTrue(any("没等到新回复" in line for line in logs))

    def test_same_text_and_same_count_with_new_message_id_is_accepted(self):
        """豆包虚拟化：条数涨到 4 就不动，答案又一样时只剩消息编号能作证。

        2026-12-01 三轮真机的事故现场：题号 6 与题号 5 都答 B，页面 1 秒就回了，
        文本与条数却双双不变，被算成"没等到新回复"，三次后整轮停机。
        """
        source, _browser, logs = self.make([
            Probe(False, "答案：B", True, 4, "63547845685567490"),
            Probe(False, "答案：B", True, 4, "63547845685567490"),
            Probe(False, "答案：B", True, 4, "63541103829660418"),
            Probe(False, "答案：B", True, 4, "63541103829660418"),
            Probe(False, "答案：B", True, 4, "63541103829660418"),
            Probe(False, "答案：B", True, 4, "63541103829660418"),
        ], reply="答案：B")
        self.assertEqual(source("题干", OPTIONS), "B")
        self.assertFalse(any("没等到新回复" in line for line in logs))

    def test_empty_message_id_stays_quiet(self):
        """站点不给编号（空串）时不能当成“又来了新回复”。"""
        source, _browser, logs = self.make(
            [Probe(False, "答案：A", True, 4)] * 400,
            reply="答案：A", cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertTrue(any("没等到新回复" in line for line in logs))


class SlowStartGraceTest(SourceTestCase):
    """S7.8 真机缺陷：题目发出去后页面进了"搜索 / 深度思考"，15s 里一个字的
    新文本都没吐（停止键在、文本还是上一题），原来按 `没等到新回复` 算一次
    miss，连续三次就把整轮叫停。规矩改成：超时且没新文本，但**页面仍在生成**
    时再宽限一轮；只有页面已经不生成（发送没生效 / 站点没反应）才立刻放弃。
    """

    OLD = "上一题的答案：A"

    def thinking(self, count):
        """页面仍在生成、文本还是上一题的那一串帧。"""
        return [Probe(True, self.OLD, False)] * count

    def test_slow_start_still_generating_gets_one_more_round(self):
        # 第 1 轮 3s 要吃掉 12 帧（假时钟 0.3×10 的浮点数差一点点），
        # 宽限前的复查再吃 1 帧，所以“思考”帧给 14 个才有余量
        source, _browser, logs = self.make(
            [idle(), generating()]                       # 发送前空闲 / 发出后开始回应
            + self.thinking(14)                          # 第 1 轮 3s 全在“思考”
            + [answer("本题答案：C")] * 8,              # 宽限里终于吐字
            reply=self.OLD, cfg=Cfg(ai_wait_ms=3000))
        self.assertEqual(source("题干", OPTIONS), "C")
        self.assertTrue(any("宽限" in line for line in logs))
        self.assertFalse(any("没等到新回复" in line for line in logs))

    def test_idle_page_gives_up_without_grace(self):
        """超时且页面已经不再生成（没停止键）→ 不宽限，立刻放过本题。"""
        source, _browser, logs = self.make(
            [idle(), generating()] + [answer(self.OLD)] * 40,
            reply=self.OLD, cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertTrue(any("没等到新回复" in line for line in logs))
        self.assertFalse(any("宽限" in line for line in logs))

    def test_grace_is_given_only_once(self):
        """宽限也只有一轮：还是不发话就认了，别把一道题等成两分钟。"""
        source, browser, logs = self.make(
            [idle(), generating()] + self.thinking(200),
            reply=self.OLD, cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertEqual(sum(1 for line in logs if "宽限" in line), 1)
        self.assertTrue(any("没等到新回复" in line for line in logs))
        self.assertLess(browser.probe_calls, 40)


class IdleGateTest(SourceTestCase):
    def test_waits_for_previous_round_to_finish(self):
        logs = []
        source, browser, _logs = self.make([
            Probe(has_stop=True, text="正在写上一题", send_enabled=False),
            Probe(has_stop=False, text="正在写上一题", send_enabled=True),
            Probe(has_stop=False, text="正在写上一题", send_enabled=True),
            Probe(has_stop=False, text="正在写上一题", send_enabled=True),
        ] + [answer("本题答案：B")] * 6, reply="正在写上一题", logs=logs)
        self.assertEqual(source("题干", OPTIONS), "B")
        self.assertTrue(any("先等它结束" in line for line in logs))
        self.assertEqual(browser.sent[0].splitlines()[-1], "D. 重载")

    def test_stop_during_idle_wait_returns_none(self):
        source, browser, _logs = self.make([
            Probe(has_stop=True, text="正在写", send_enabled=False),
        ] * 50, clock=FakeClock(stop_after=0.5))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertEqual(browser.sent, [])


class StopAndErrorTest(SourceTestCase):
    def test_stop_during_wait_returns_none(self):
        source, _browser, _logs = self.make([
            idle(), generating(), generating(),
        ] * 50, clock=FakeClock(stop_after=2.0))
        self.assertIsNone(source("题干", OPTIONS))

    def test_send_failure_returns_none(self):
        source, browser, logs = self.make([idle()], send="no-input")
        self.assertIsNone(source("题干", OPTIONS))
        self.assertEqual(len(browser.sent), 1)
        self.assertTrue(any("没能发出题目" in line for line in logs))

    def test_no_send_hints_login(self):
        """输入框里的字没被收走（未登录）→ 直接跳过本题，并提示去登录。"""
        source, browser, logs = self.make([idle()], send=pagejs.NO_SEND)
        self.assertIsNone(source("题干", OPTIONS))
        self.assertEqual(len(browser.sent), 1)
        self.assertTrue(any("登录态可能已失效" in line for line in logs))

    def test_probe_exception_is_treated_as_generating(self):
        source, _browser, logs = self.make(
            [idle()], probe_error=RuntimeError("页面导航中"),
            cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干", OPTIONS))
        self.assertTrue(any("按仍在生成处理" in line for line in logs))

    def test_send_exception_returns_none(self):
        class Broken(FakeBrowser):
            def send_text(self, text):
                raise RuntimeError("JS 超时")

        browser = Broken([idle()])
        clock = FakeClock()
        source = BrowserAnswerSource(browser, Cfg(), clock=clock,
                                     sleep=clock.sleep, log=lambda m: None)
        self.assertIsNone(source("题干", OPTIONS))

    def test_read_reply_exception_degrades_to_empty(self):
        class Broken(FakeBrowser):
            def read_reply(self):
                raise RuntimeError("读不到")

        browser = Broken([idle()] + [generating()] + [answer("答案：A")] * 4)
        clock = FakeClock()
        source = BrowserAnswerSource(browser, Cfg(), clock=clock,
                                     sleep=clock.sleep, log=lambda m: None)
        self.assertEqual(source("题干", OPTIONS), "A")


class FatalStopTest(SourceTestCase):
    """题发不出去不能“每轮重发同一题”直到撞失败上限：要立刻通知外壳停机。"""

    def test_stop_before_anything_returns_none(self):
        source, browser, _logs = self.make([idle()], should_stop=lambda: True)
        self.assertIsNone(source("题干", OPTIONS))
        self.assertEqual(browser.probe_calls, 0)
        self.assertEqual(browser.sent, [])

    def test_no_send_calls_fatal_once(self):
        stops = []
        source, browser, logs = self.make([idle()], send=pagejs.NO_SEND,
                                         fatal=stops.append)
        self.assertIsNone(source("题干", OPTIONS))
        self.assertEqual(len(browser.sent), 1)
        self.assertEqual(len(stops), 1)
        self.assertIn("发不出题目", stops[0])
        self.assertTrue(any("没能发出题目" in line for line in logs))

    def test_no_input_is_not_fatal(self):
        """找不到输入框（页面还没渲染完）可以再试，不升级成致命错误。"""
        stops = []
        source, _browser, _logs = self.make([idle()], send=pagejs.NO_INPUT,
                                            fatal=stops.append)
        self.assertIsNone(source("题干", OPTIONS))
        self.assertEqual(stops, [])

    def test_fatal_exception_does_not_escape(self):
        def boom(_message):
            raise RuntimeError("外壳已销毁")

        source, _browser, _logs = self.make([idle()], send=pagejs.NO_SEND,
                                           fatal=boom)
        self.assertIsNone(source("题干", OPTIONS))

    def test_stop_after_send_ends_wait_immediately(self):
        """发送之后外壳要求停止：不等满一轮稳定判定，立刻交白卷。"""
        flags = {"stop": False}

        class Stops(FakeBrowser):
            def send_text(self, text):
                flags["stop"] = True
                return super().send_text(text)

        browser = Stops([idle(), generating()] + [answer("答案：B")] * 10)
        clock = FakeClock()
        source = BrowserAnswerSource(browser, Cfg(), clock=clock,
                                    sleep=clock.sleep, log=lambda m: None,
                                    should_stop=lambda: flags["stop"])
        self.assertIsNone(source("题干", OPTIONS))
        self.assertEqual(len(browser.sent), 1)
        self.assertLess(browser.probe_calls, 5)


class ComposeTest(SourceTestCase):
    def test_prompt_question_and_options_order(self):
        source, browser, _logs = self.make(
            [idle(), generating()] + [answer("答案：A")] * 4)
        source("题干在这里", OPTIONS)
        lines = browser.sent[0].splitlines()
        self.assertEqual(lines[0], "请给出答案。")
        self.assertEqual(lines[1], "题干在这里")
        self.assertEqual(lines[2], "A. 封装")
        self.assertNotIn(AI_RETRY_TIP, browser.sent[0])

    def test_miss_appends_retry_tip(self):
        source, browser, _logs = self.make(
            [idle(), generating()] + [answer("答案：A")] * 4)
        source("题干", OPTIONS, miss=1)
        self.assertIn(AI_RETRY_TIP, browser.sent[0])
        self.assertTrue(browser.sent[0].endswith(AI_RETRY_TIP))

    def test_empty_prompt_is_skipped(self):
        source, browser, _logs = self.make(
            [idle(), generating()] + [answer("答案：A")] * 4, cfg=Cfg(prompt=""))
        source("题干", OPTIONS)
        self.assertEqual(browser.sent[0].splitlines()[0], "题干")

    def test_timeout_follows_ai_wait_ms(self):
        source, _browser, _logs = self.make([idle()], cfg=Cfg(ai_wait_ms=20000))
        self.assertEqual(source._timeout_s(), 20.0)
        source2, _b2, _l2 = self.make([idle()], cfg=Cfg(ai_wait_ms=0))
        self.assertEqual(source2._timeout_s(), 3.0)

    def test_auto_delay_uses_the_program_ceiling(self):
        """S10：自动判定时不吃 `ai_wait_ms`，改成“稳定就取 + 程序给的宽上限”。"""
        source, _browser, _logs = self.make(
            [idle()], cfg=Cfg(ai_wait_ms=9000, delay_auto=True))
        self.assertEqual(source._timeout_s(), AUTO_AI_WAIT_S)


class CleanEssayTest(unittest.TestCase):
    """S22：AI 的回复要压成能直接粘进聊天框的一行答案。"""

    def test_prefix_and_markdown_are_stripped(self):
        self.assertEqual(clean_essay("**答案：**加强客户身份识别"),
                         "加强客户身份识别")

    def test_line_breaks_fold_into_one_line(self):
        """聊天框是单行 textarea，换行会被吞掉，所以先并成一行。"""
        self.assertEqual(clean_essay("风险按层级传导\n最终落到客户"),
                         "风险按层级传导 最终落到客户")

    def test_tail_explanation_is_dropped(self):
        self.assertEqual(clean_essay("逐级传导至客户。\n解析：因为…"),
                         "逐级传导至客户。")

    def test_code_fence_is_unwrapped(self):
        self.assertEqual(clean_essay("```\n分级管控\n```"), "分级管控")

    def test_long_answer_is_trimmed_at_a_sentence_end(self):
        # 第一句在 80 字的后半段收尾：宁可短一句，也不把一句话劈成两半
        text = "风险逐级传导" * 8 + "。" + "补充说明" * 20
        got = clean_essay(text)
        self.assertLessEqual(len(got), 80)
        self.assertEqual(got, "风险逐级传导" * 8 + "。")

    def test_empty_text(self):
        self.assertEqual(clean_essay(""), "")
        self.assertEqual(clean_essay(None), "")


class EssaySourceTest(SourceTestCase):
    """S22：同一个内置浏览器，答案要的是一段文字而不是选项字母。"""

    def make_essay(self, probes, reply="", cfg=None, logs=None):
        browser = FakeBrowser(probes, reply=reply)
        clock = FakeClock()
        logs = logs if logs is not None else []
        source = EssayAnswerSource(browser, cfg or Cfg(), clock=clock,
                                   sleep=clock.sleep, log=logs.append)
        return source, browser, logs

    def test_answer_comes_back_as_one_line_text(self):
        source, _browser, logs = self.make_essay(
            [idle(), generating()] + [answer("答案：风险逐级传导，最终落到客户。")] * 8)
        self.assertEqual(source("请说明风险传导的路径"),
                         "风险逐级传导，最终落到客户。")
        self.assertTrue(any("简答题答案：" in line for line in logs))

    def test_prompt_is_the_essay_one_and_has_no_option_lines(self):
        source, browser, _logs = self.make_essay(
            [idle(), generating()] + [answer("分级管控")] * 8)
        source("请说明风险传导的路径", {"A": {"text": "封装"}})
        sent = browser.sent[0]
        self.assertIn(DEFAULT_ESSAY_PROMPT.splitlines()[0], sent,
                      "默认用 config 里的简答指令，不是选择题那串")
        self.assertTrue(sent.endswith("请说明风险传导的路径"))
        self.assertNotIn("A. 封装", sent)

    def test_hand_written_essay_prompt_wins(self):
        source, browser, _logs = self.make_essay(
            [idle(), generating()] + [answer("分级管控")] * 8,
            cfg=Cfg(essay_prompt="这是简答题，50 字内作答"))
        source("题干")
        self.assertEqual(browser.sent[0], "这是简答题，50 字内作答\n题干")

    def test_short_answer_is_not_treated_as_placeholder(self):
        """简答答案可能就四个字，不能按选择题那条“短文本=占位词”丢掉。"""
        source, _browser, _logs = self.make_essay(
            [idle()] + [answer("分级管控")] * 8)
        self.assertEqual(source("题干"), "分级管控")

    def test_empty_reply_returns_none(self):
        source, _browser, logs = self.make_essay(
            [idle(), generating()] + [Probe(False, "", True)] * 200,
            cfg=Cfg(ai_wait_ms=3000))
        self.assertIsNone(source("题干"))
        self.assertTrue(any("没有可用的文字答案" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
