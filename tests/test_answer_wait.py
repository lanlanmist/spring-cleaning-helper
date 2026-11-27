# -*- coding: utf-8 -*-
"""S6a：`core.answer.wait` —— 页面稳定判定。

核心是"看到不动了就走"，所以测试把时间做成可数的：`FakeClock` 的
`sleep()` 同时推进时钟与累计等待，于是"轮询了几次、一共等了多久"
都能精确断言，不用真的等 20 秒。

三种真机上真会遇到的形状都摆出来：边写边涨、停一下又续写、
以及发送键一直灰着（生成完但还没回位）。
"""

import unittest

from core.answer.wait import (STABLE, STOPPED, TIMEOUT, AnswerWaiter, Probe)
from tests.fakes import FakeClock


class ProbeTest(unittest.TestCase):

    def test_defaults_are_settled_empty_page(self):
        probe = Probe()
        self.assertFalse(probe.has_stop)
        self.assertEqual("", probe.text)
        self.assertTrue(probe.send_enabled)

    def test_none_text_becomes_empty(self):
        self.assertEqual("", Probe(False, None).text)

    def test_repr_shows_length(self):
        self.assertIn("len=3", repr(Probe(False, "abc")))


def run(probes, **kwargs):
    """按顺序喂 Probe（用尽后重复最后一个）；返回 (status, text, clock)。"""
    clock = FakeClock()
    seq = list(probes)
    state = {"index": 0}

    def probe():
        index = min(state["index"], len(seq) - 1)
        state["index"] += 1
        return seq[index]

    kwargs.setdefault("clock", clock.now)
    kwargs.setdefault("sleep", clock.advance)
    status, text = AnswerWaiter(probe, **kwargs).run()
    return status, text, clock


class StableTest(unittest.TestCase):

    def test_growth_then_stop_is_stable(self):
        status, text, clock = run([
            Probe(True, "a" * 10),     # 生成中
            Probe(True, "a" * 20),     # 还在长
            Probe(False, "a" * 20),    # 停了，第一次比较
            Probe(False, "a" * 20),    # 第二次比较 → 稳定
        ])
        self.assertEqual(STABLE, status)
        self.assertEqual("a" * 20, text)
        self.assertAlmostEqual(0.9, clock.slept, places=6)

    def test_min_wait_is_respected(self):
        """页面一上来就不动，也要等满 800ms——首包可能还没到。"""
        status, _text, clock = run([Probe(False, "B")])
        self.assertEqual(STABLE, status)
        self.assertGreaterEqual(clock.slept, 0.8)

    def test_growth_resets_the_streak(self):
        status, text, clock = run([
            Probe(False, "a" * 10),
            Probe(False, "a" * 10),
            Probe(False, "a" * 20),    # 又长了一截，前面的静默作废
            Probe(False, "a" * 20),
            Probe(False, "a" * 20),
        ])
        self.assertEqual(STABLE, status)
        self.assertEqual("a" * 20, text)
        self.assertGreater(clock.slept, 0.9)

    def test_stable_polls_controls_the_silent_window(self):
        """0.8s 下限不变，多一次比较就多等一个轮询周期。"""
        _s1, _t1, fast = run([Probe(False, "a")], stable_polls=1,
                             min_wait_s=0.3)
        _s2, _t2, slow = run([Probe(False, "a")], stable_polls=2,
                             min_wait_s=0.3)
        self.assertAlmostEqual(0.3, fast.slept, places=6)
        self.assertAlmostEqual(0.6, slow.slept, places=6)


class NotStableTest(unittest.TestCase):

    def test_stop_button_keeps_waiting_until_timeout(self):
        status, _text, _clock = run([Probe(True, "生成中")], timeout_s=1.0)
        self.assertEqual(TIMEOUT, status)

    def test_disabled_send_button_keeps_waiting(self):
        status, _text, _clock = run([Probe(False, "完", send_enabled=False)],
                                    timeout_s=1.0)
        self.assertEqual(TIMEOUT, status)

    def test_timeout_returns_partial_text(self):
        status, text, _clock = run([Probe(True, "只有一半")], timeout_s=1.0)
        self.assertEqual(TIMEOUT, status)
        self.assertEqual("只有一半", text)


class StopTest(unittest.TestCase):

    def test_should_stop_before_first_probe(self):
        called = []
        waiter = AnswerWaiter(lambda: called.append(1) or Probe(False, "x"),
                              clock=FakeClock().now,
                              sleep=lambda seconds: False,
                              should_stop=lambda: True)
        self.assertEqual((STOPPED, ""), waiter.run())
        self.assertEqual([], called, "已经要求停止就不该再读页面")

    def test_sleep_reports_stop(self):
        status, _text, _clock = run([Probe(True, "x")],
                                    sleep=lambda seconds: True)
        self.assertEqual(STOPPED, status)

    def test_stop_midway_returns_current_text(self):
        clock = FakeClock()
        seq = iter([Probe(True, "一"), Probe(True, "一二")])

        def probe():
            return next(seq, Probe(True, "一二"))

        waiter = AnswerWaiter(
            probe, clock=clock.now, sleep=clock.advance,
            should_stop=lambda: clock.t >= 0.6, timeout_s=10)
        status, text = waiter.run()
        self.assertEqual(STOPPED, status)
        self.assertEqual("一二", text)


class ProbeErrorTest(unittest.TestCase):

    def test_error_is_treated_as_generating(self):
        """页面导航中 JS 执行失败：不能当成"稳定"，必须继续等。"""
        logs = []
        state = {"first": True}

        def probe():
            if state["first"]:
                state["first"] = False
                raise RuntimeError("页面正在导航")
            return Probe(True, "生成中")

        clock = FakeClock()
        waiter = AnswerWaiter(probe, clock=clock.now, sleep=clock.advance,
                              timeout_s=1.0, log=logs.append)
        status, _text = waiter.run()
        self.assertEqual(TIMEOUT, status)
        self.assertTrue(any("轮询出错" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
