# -*- coding: utf-8 -*-
"""答题页与判分页的拼接：_record_result / _finish_export 两条粘合逻辑。

S4.4 起这两段住在 `core.session.Session`：判分页只读得到正确答案，题干要由
答题页先存。这里用一个不启动线程的 Session（adb 为空、OCR 不跑）跑这段逻辑，
与旧版一样不碰手机。
"""

import os
import shutil
import tempfile
import unittest

import numpy as np

from app_state import RunConfig
from core.exporter import MD_NAME, SessionExporter
from core.session import Session
from tests.fakes import RecordingHooks


def run_config(**overrides):
    base = dict(prompt="请只回答案字母", ai_wait_ms=0, click_response_ms=0,
                step_ms=0, scroll_settle_ms=0, question_limit=0,
                save_records=False, save_shots=False, save_questions=False,
                auto_scroll=False)
    base.update(overrides)
    return RunConfig(**base)


def make_session(run_dir, shot_dir=None, save_shots=False):
    hooks = RecordingHooks()
    session = Session(
        None, run_config(save_shots=save_shots), hooks,
        ocr=lambda frame: [],
        exporter=SessionExporter(run_dir, on_warn=hooks.logs.append),
        run_dir=run_dir, shot_dir=shot_dir)
    return session, hooks


class RecordResultTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="records_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def read_md(self):
        with open(os.path.join(self.dir, MD_NAME), encoding="utf-8") as f:
            return f.read()

    def test_pending_merged_with_correct(self):
        session, _hooks = make_session(self.dir)
        session.stats["answered"] = 1
        session.pending_record = {"time": "10:00:01",
                                  "question": "[多选题] 题干正文",
                                  "options": {"A": "甲", "B": "乙"}}
        session._record_result("A,B")
        record = session.exporter.records[0]
        self.assertEqual(record["index"], 1)
        self.assertEqual(record["qtype"], "多选题")
        self.assertEqual(record["question"], "题干正文")
        self.assertEqual(record["correct"], "A,B")
        self.assertIsNone(session.pending_record)   # 消费后清空，避免错配下一题

    def test_missing_pending_still_writes_row(self):
        """判分页到达时没有答题页记录（中途启动等）：照写一行，题干留占位。"""
        session, _hooks = make_session(self.dir)
        session.stats["answered"] = 1
        session._record_result("C")
        self.assertEqual(session.exporter.count, 1)
        self.assertEqual(session.exporter.records[0]["correct"], "C")
        self.assertIn("未采集到答题页内容", self.read_md())

    def test_missing_correct_kept_empty(self):
        session, _hooks = make_session(self.dir)
        session.stats["answered"] = 1
        session.pending_record = {"time": "10:00:02", "question": "单选题干",
                                  "options": {"A": "甲"}}
        session._record_result("")
        self.assertEqual(session.exporter.records[0]["correct"], "")
        self.assertIn("未识别到正确答案", self.read_md())

    def test_export_failure_does_not_raise(self):
        """导出异常只记日志：答题流程不能因为写盘失败而中断。"""
        session, hooks = make_session(self.dir)

        def boom(record):
            raise OSError("磁盘满")

        session.exporter.add = boom
        session.stats["answered"] = 1
        session.pending_record = {"question": "题干"}
        session._record_result("A")            # 不应抛异常
        self.assertTrue(any("写入失败" in m for m in hooks.logs))

    def test_no_exporter_is_silent(self):
        """不勾选“保存题目与答案”时：既不写盘，也不报错。"""
        session, hooks = make_session(self.dir)
        session.exporter = None
        session.pending_record = {"question": "题干"}
        session._record_result("A")
        self.assertEqual([], hooks.logs)
        self.assertIsNone(session.pending_record)


class FinishExportTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="finish_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_empty_batch_removes_dirs(self):
        shot_dir = os.path.join(self.dir, "截图")
        os.makedirs(shot_dir)
        session, hooks = make_session(self.dir, shot_dir=shot_dir)
        session._finish_export()
        self.assertFalse(os.path.exists(self.dir))       # 截图子目录一并清掉
        self.assertEqual(2, sum("已清理空目录" in m for m in hooks.logs))

    def test_non_empty_dir_is_kept(self):
        """目录里有别的东西（例如手工放的文件）时一律保留。"""
        session, hooks = make_session(self.dir)
        with open(os.path.join(self.dir, "笔记.txt"), "w", encoding="utf-8") as f:
            f.write("x")
        session._finish_export()
        self.assertTrue(os.path.isdir(self.dir))
        self.assertTrue(any("已保留" in m for m in hooks.logs))

    def test_batch_with_records(self):
        session, hooks = make_session(self.dir)
        session.stats["answered"] = 1
        session.pending_record = {"question": "题干"}
        session._record_result("A")
        session._finish_export()
        self.assertTrue(os.path.isfile(os.path.join(self.dir, MD_NAME)))
        self.assertTrue(any("已保存" in m for m in hooks.logs))
        self.assertIsNone(session.exporter)     # 收尾后不再持有，防止重复 finalize


class RevealAnswerTest(unittest.TestCase):
    """判分页答案被切在屏幕下沿外时（真机 006/008），补一次下滚再读。"""

    def setUp(self):
        self.frame = np.zeros((200, 100, 3), dtype=np.uint8)

    def make(self, lines):
        session, hooks = make_session(tempfile.mkdtemp(prefix="reveal_"))
        session.scrolls = []
        session._scroll_page = lambda w, h, reverse=False: session.scrolls.append(
            (w, h))
        session._snapshot = lambda: (self.frame, lines)
        return session, hooks

    def test_scrolls_once_when_answer_missing(self):
        session, hooks = self.make(
            [([[0, 0], [90, 0], [90, 20], [0, 20]], "正确答案：B")])
        frame, _lines, correct = session._reveal_correct_answer(
            self.frame, [], None)
        self.assertEqual("B", correct)
        self.assertEqual(1, len(session.scrolls))
        self.assertTrue(any("滚动后读到正确答案" in m for m in hooks.logs))
        self.assertIs(frame, self.frame)        # 截图用滚动后的那一屏

    def test_no_scroll_when_answer_known(self):
        session, _hooks = self.make([])
        _frame, _lines, correct = session._reveal_correct_answer(
            self.frame, [], "A")
        self.assertEqual("A", correct)
        self.assertEqual([], session.scrolls)

    def test_missing_frame_is_noop(self):
        session, _hooks = self.make([])
        _frame, _lines, correct = session._reveal_correct_answer(None, [], None)
        self.assertIsNone(correct)
        self.assertEqual([], session.scrolls)


if __name__ == "__main__":
    unittest.main()
