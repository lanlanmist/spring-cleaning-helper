# -*- coding: utf-8 -*-
"""S7.8：CDP 取题接进 `Session`（读 DOM，读不到就回退 OCR）。

被测的是**接线**，不是 CDP 通道本身（那在 `tests/test_cdp.py`）：

- 注入了 `cdp` 且 DOM 完整：题干与选项坐标都来自 DOM，点击直接用 `px`，
  不再解析 OCR、不再滚动采集、不再点代码块「复制」；
- CDP 抛 `CdpError` / `ok=False` / 题干或选项不全：这一轮当场回退 OCR，
  日志里说明原因，答题照旧完成；
- 没注入 `cdp`：老路径一字不变；
- `run()` 结束无论怎么收场都要 `cdp.close()`，收尾失败只记日志。

用 `FakeCdp` 顶替通道：它按预设返回一份 DOM（结构取自 S7.4 真机证据
`_build/cdp_live_check.json`），并把 `quiz()` / `close()` 的调用次数记下来。
"""

import unittest

import numpy as np

from core import cdp as cdp_channel
from core.session import Session, _dom_question
from tests.fakes import FakeAdb, FakeClock, RecordingHooks
from tests.test_session_fsm import run_config

FRAME = np.zeros((1000, 600, 3), dtype=np.uint8)


def line(y, text, x=0):
    return ([[x, y], [x + 200, y], [x + 200, y + 20], [x, y + 20]], text)


# 这一屏的 OCR 行只在“回退 OCR”的用例里有意义；DOM 命中时它不该被解析
QUESTION = [line(500, "A. 选项甲"), line(560, "B. 选项乙")]

# 取自 S7.4 真机：题干与选项都已是 `normalize_quiz()` 擦干净的那份
DOM_QUIZ = {
    "ok": True,
    "type": "单选题",
    "index": "1/5",
    "stem": "借款人申请贷款展期，应在到期日之前向谁提出？",
    "options": [
        {"label": "A", "text": "客户经理", "px": [540, 893]},
        {"label": "B", "text": "风险管理部", "px": [540, 1056]},
        {"label": "C", "text": "行长", "px": [540, 1220]},
        {"label": "D", "text": "无需申请", "px": [540, 1383]},
    ],
    "route": "/szjnXxqh/answer",
    "dpr": 2.75,
}


class FakeCdp:
    """CDP 通道替身：返回预设 DOM，按需抛错，记录 quiz/close 次数。"""

    def __init__(self, data=None, error=None, close_error=None):
        self.data = data
        self.error = error
        self.close_error = close_error
        self.quizzes = 0
        self.closes = 0

    def quiz(self):
        self.quizzes += 1
        if self.error is not None:
            raise self.error
        return self.data

    def close(self):
        self.closes += 1
        if self.close_error is not None:
            raise self.close_error


def ocr_option_pos():
    """回退 OCR 时的选项坐标（与 DOM 的 px 刻意不同，好分辨走的是哪条）。"""
    return ("OCR 读到的题干",
            {"A": {"text": "选项甲", "pos": (100.0, 510.0)},
             "B": {"text": "选项乙", "pos": (100.0, 570.0)}})


def make(cdp=None, answerer=None, parse=None, clipboard=None):
    hooks = RecordingHooks()
    clock = FakeClock()
    adb = FakeAdb([FRAME])
    session = Session(
        adb, run_config(), hooks,
        ocr=lambda frame: [],
        answerer=answerer,
        clock=clock.now, waiter=clock.advance,
        clipboard=clipboard, cdp=cdp)
    if parse is not None:
        session._parse_page = parse
    session._pending = (FRAME, QUESTION)
    session._wait_and_submit = lambda timeout: True
    return session, hooks, adb


def return_answer(letter):
    """答案来源：不管题干是什么都回这个字母。"""
    return lambda text, options, miss=0: letter


class DomQuizTest(unittest.TestCase):
    """DOM 完整时：题干、选项、坐标全用 DOM 那份。"""

    def test_dom_supplies_stem_and_px_taps(self):
        session, hooks, adb = make(cdp=FakeCdp(DOM_QUIZ),
                                   answerer=return_answer("B"))
        # 回放里没有判分页，`answered` 不计数；这里只看“题从哪来、点在哪”
        session.run(max_rounds=1)
        # px 是设备像素，与 adb tap 同一坐标系：原样点，不换算
        self.assertEqual([(540, 1056)], adb.taps)
        self.assertEqual(DOM_QUIZ["stem"], session.pending_record["question"])
        self.assertEqual({"A": "客户经理", "B": "风险管理部",
                          "C": "行长", "D": "无需申请"},
                         session.pending_record["options"])
        self.assertIn("CDP 取题：单选题 1/5，4 个选项", hooks.texts())

    def test_dom_hit_skips_ocr_parse_scroll_and_clipboard(self):
        """DOM 命中时 OCR 解析、滚动采集、代码块「复制」都不该发生。"""
        calls = []

        def parse(frame, lines):
            calls.append("parse")
            return ocr_option_pos()

        def clipboard():
            calls.append("clipboard-read")
            return ""

        session, hooks, adb = make(cdp=FakeCdp(DOM_QUIZ),
                                   answerer=return_answer("C"),
                                   parse=parse, clipboard=clipboard)
        self.assertTrue(session.run_once())
        self.assertEqual([], calls)
        self.assertEqual([], adb.swipes)
        self.assertEqual([(540, 1220)], adb.taps)
        # 发给 AI 的就是 DOM 题干原文，没有“右缘截断”的标注
        self.assertNotIn("右缘截断", hooks.texts())

    def test_answer_text_is_the_dom_stem(self):
        seen = []

        def answerer(text, options, miss=0):
            seen.append((text, sorted(options)))
            return "A"

        session, _hooks, _adb = make(cdp=FakeCdp(DOM_QUIZ),
                                     answerer=answerer)
        session.run_once()
        self.assertEqual([(DOM_QUIZ["stem"], ["A", "B", "C", "D"])], seen)


class FallbackTest(unittest.TestCase):
    """CDP 这一轮没取到题：当场回退 OCR，答题照旧完成。"""

    def test_cdp_error_falls_back_to_ocr(self):
        parse_calls = []

        def parse(frame, lines):
            parse_calls.append(lines)
            return ocr_option_pos()

        session, hooks, adb = make(
            cdp=FakeCdp(error=cdp_channel.CdpError("端口打不通")),
            answerer=return_answer("A"), parse=parse)
        self.assertTrue(session.run_once())
        self.assertEqual(1, len(parse_calls))
        self.assertEqual([(100, 510)], adb.taps)
        self.assertIn("CDP 取题失败（端口打不通），回退 OCR 解析", hooks.texts())
        self.assertEqual("OCR 读到的题干", session.pending_record["question"])

    def test_unexpected_error_also_falls_back(self):
        """通道里冒出非 CdpError 的异常也不许掀翻线程。"""
        session, hooks, _adb = make(
            cdp=FakeCdp(error=RuntimeError("socket 炸了")),
            answerer=return_answer("A"),
            parse=lambda frame, lines: ocr_option_pos())
        self.assertTrue(session.run_once())
        self.assertIn("CDP 取题异常（socket 炸了），回退 OCR 解析", hooks.texts())

    def test_not_a_quiz_page_falls_back(self):
        session, hooks, _adb = make(cdp=FakeCdp({"ok": False}),
                                    answerer=return_answer("A"),
                                    parse=lambda f, ls: ocr_option_pos())
        self.assertTrue(session.run_once())
        self.assertIn("没读出答题页", hooks.texts())
        self.assertIn("回退 OCR 解析", hooks.texts())

    def test_incomplete_dom_falls_back(self):
        cases = [
            ("题干为空", {"ok": True, "stem": "",
                          "options": DOM_QUIZ["options"]}),
            ("只有一个选项", {"ok": True, "stem": "题干",
                              "options": DOM_QUIZ["options"][:1]}),
        ]
        for name, data in cases:
            with self.subTest(name=name):
                session, hooks, adb = make(cdp=FakeCdp(data),
                                           answerer=return_answer("B"),
                                           parse=lambda f, ls: ocr_option_pos())
                self.assertTrue(session.run_once())
                self.assertIn("题目不完整", hooks.texts())
                self.assertIn("回退 OCR 解析", hooks.texts())
                self.assertEqual([(100, 570)], adb.taps)

    def test_without_cdp_the_ocr_path_is_unchanged(self):
        session, hooks, adb = make(cdp=None, answerer=return_answer("B"),
                                   parse=lambda f, ls: ocr_option_pos())
        self.assertTrue(session.run_once())
        self.assertEqual([(100, 570)], adb.taps)
        self.assertNotIn("CDP", hooks.texts())


class CloseTest(unittest.TestCase):
    """收尾：`run()` 的 finally 里关掉 CDP，失败只记日志。"""

    def test_run_closes_the_session(self):
        cdp = FakeCdp(DOM_QUIZ)
        session, _hooks, _adb = make(cdp=cdp, answerer=return_answer("A"))
        session.run(max_rounds=1)
        self.assertEqual(1, cdp.closes)

    def test_close_error_is_only_logged(self):
        cdp = FakeCdp(DOM_QUIZ, close_error=OSError("forward 已经没了"))
        session, hooks, _adb = make(cdp=cdp, answerer=return_answer("A"))
        session.run(max_rounds=1)
        self.assertEqual(1, cdp.closes)
        self.assertIn("CDP 收尾失败（可忽略）：forward 已经没了", hooks.texts())
        self.assertIn(">>> 自动化已安全停止", hooks.texts())

    def test_run_without_cdp_does_not_close_anything(self):
        session, hooks, _adb = make(cdp=None, answerer=return_answer("A"),
                                    parse=lambda f, ls: ocr_option_pos())
        session.run(max_rounds=1)
        self.assertNotIn("CDP 收尾失败", hooks.texts())


class DomQuestionTest(unittest.TestCase):
    """`_dom_question()`：脏数据只挑得出干净的那部分。"""

    def test_rejects_empty_input(self):
        self.assertEqual(("", {}), _dom_question(None))
        self.assertEqual(("", {}), _dom_question({"ok": False, "stem": "x"}))

    def test_skips_bad_letters_and_bad_px(self):
        data = {
            "ok": True,
            "stem": "  题干  ",
            "options": [
                {"label": "a", "text": "甲", "px": [10, 20]},
                {"label": "AB", "text": "乙", "px": [30, 40]},
                {"label": "C", "text": "丙", "px": [50]},
                {"label": "D", "text": "丁", "px": ["x", "y"]},
                {"label": "E", "text": "戊", "px": (60, 70)},
                {"label": "F", "text": "己", "px": [80, 90], "raw": "F.F:己"},
                "不是字典",
            ],
        }
        stem, options = _dom_question(data)
        self.assertEqual("题干", stem)
        self.assertEqual({"A": (10.0, 20.0), "E": (60.0, 70.0),
                          "F": (80.0, 90.0)},
                         {k: v["pos"] for k, v in options.items()})
        self.assertEqual("己", options["F"]["text"])


if __name__ == "__main__":
    unittest.main()
