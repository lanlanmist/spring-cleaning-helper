# -*- coding: utf-8 -*-
"""S10：延时自动判定与超能自动上限（`core.session` 的两条新口径）。

- `delay_auto=True` 时四个延时滑条不生效，改吃 `config.AUTO_*` 下限；
  提交窗口反向放宽到 `AUTO_SUBMIT_WAIT_S`（出现就点，早返回不慢）。
- `question_limit_enabled=False` 时上限由编排按“任务目标 / 已练习”算：换**科目**
  要重设基线（累计已答直接比新上限的话，第二个科目一进去就“已超额”），同一
  科目里换组则不重设（S11）；算不出来就退回手动值。
"""

import unittest

import numpy as np

import config
from core.session import Session
from tests.fakes import FakeAdb, FakeClock, RecordingHooks
from tests.test_session_fsm import run_config

FRAME = np.zeros((1000, 600, 3), dtype=np.uint8)


class FakeFlow:
    """只提供 `auto_limit()` 与 `token` / `subject`（Session 只看这三样）。"""

    def __init__(self, limit=0, token=1, subject="科技法规"):
        self.limit = limit
        self.token = token
        self.subject = subject
        self.calls = 0

    def auto_limit(self):
        self.calls += 1
        return self.limit


def make(flow=None, **overrides):
    hooks = RecordingHooks()
    clock = FakeClock()
    session = Session(FakeAdb([FRAME]), run_config(**overrides), hooks,
                      ocr=lambda frame: [], clock=clock.now,
                      waiter=clock.advance, flow=flow)
    return session, hooks


class DelayTest(unittest.TestCase):
    def test_manual_mode_uses_the_sliders(self):
        session, _hooks = make(step_ms=420, click_response_ms=900,
                               scroll_settle_ms=1700)
        self.assertAlmostEqual(session._delay_s(session.cfg.step_ms,
                                                config.AUTO_STEP_MS), 0.42)
        self.assertAlmostEqual(session._submit_wait_s(), 0.9)
        self.assertAlmostEqual(
            session._delay_s(session.cfg.scroll_settle_ms,
                             config.AUTO_SCROLL_SETTLE_MS), 1.7)

    def test_auto_mode_ignores_the_sliders(self):
        session, _hooks = make(delay_auto=True, step_ms=3000,
                               click_response_ms=9000, scroll_settle_ms=9000)
        self.assertAlmostEqual(session._delay_s(session.cfg.step_ms,
                                                config.AUTO_STEP_MS),
                               config.AUTO_STEP_MS / 1000.0)
        self.assertAlmostEqual(session._submit_wait_s(),
                               config.AUTO_SUBMIT_WAIT_S)
        self.assertAlmostEqual(
            session._delay_s(session.cfg.scroll_settle_ms,
                             config.AUTO_SCROLL_SETTLE_MS),
            config.AUTO_SCROLL_SETTLE_MS / 1000.0)


class LimitTest(unittest.TestCase):
    def test_manual_limit_wins_when_the_toggle_is_on(self):
        flow = FakeFlow(limit=11)
        session, _hooks = make(flow=flow, question_limit=4,
                               question_limit_enabled=True)
        self.assertEqual((4, 0), session._limit_now())
        self.assertEqual(0, flow.calls, "开关开着就不该去问编排")

    def test_supermode_limit_comes_with_the_subject_mark(self):
        session, _hooks = make(flow=FakeFlow(limit=7, token=3),
                               question_limit=4, question_limit_enabled=False)
        self.assertEqual((7, 3), session._limit_now())

    def test_unreadable_limit_falls_back_to_manual(self):
        """识别还没到位（0）时先按手动值值守，别放着无限跑。"""
        session, _hooks = make(flow=FakeFlow(limit=0),
                               question_limit=4, question_limit_enabled=False)
        self.assertEqual((4, 0), session._limit_now())

    def test_no_flow_falls_back_to_manual(self):
        session, _hooks = make(flow=None, question_limit=4,
                               question_limit_enabled=False)
        self.assertEqual((4, 0), session._limit_now())

    def test_reached_after_the_limit(self):
        session, hooks = make(flow=FakeFlow(limit=2), question_limit_enabled=False)
        self.assertFalse(session._limit_reached())     # 起跑：基线 0，一题没答
        self.assertIn("「科技法规」本次上限 2 题", hooks.texts())
        session.stats["answered"] = 1
        self.assertFalse(session._limit_reached())
        session.stats["answered"] = 2
        self.assertTrue(session._limit_reached())
        self.assertIn("达到「科技法规」本次上限 2 题", hooks.texts())

    def test_new_subject_restarts_the_baseline(self):
        flow = FakeFlow(limit=2, token=1)
        session, hooks = make(flow=flow, question_limit_enabled=False)
        self.assertFalse(session._limit_reached())    # 第一个科目：基线 0
        session.stats["answered"] = 2
        self.assertTrue(session._limit_reached())     # 第一个科目答满 2 题
        flow.token = 2                                # 换科目：上限重新按新科目算
        flow.subject = "重点业务"
        self.assertFalse(session._limit_reached())
        self.assertIn("从第 3 题起算", hooks.texts())
        session.stats["answered"] = 4
        self.assertTrue(session._limit_reached())

    def test_same_subject_keeps_the_baseline(self):
        """同一科目答完一组回列表重进：token 不变，预算不重算（S11）。"""
        flow = FakeFlow(limit=19, token=1)
        session, _hooks = make(flow=flow, question_limit_enabled=False)
        self.assertFalse(session._limit_reached())
        session.stats["answered"] = 18
        self.assertFalse(session._limit_reached())
        session.stats["answered"] = 19
        self.assertTrue(session._limit_reached(),
                        "同科目第 19 题就该到上限，不能再重设基线")

    def test_zero_limit_means_run_forever(self):
        session, _hooks = make(flow=FakeFlow(limit=0), question_limit=0,
                               question_limit_enabled=False)
        session.stats["answered"] = 999
        self.assertFalse(session._limit_reached())


if __name__ == "__main__":
    unittest.main()
