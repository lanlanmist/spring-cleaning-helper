# -*- coding: utf-8 -*-
"""超能模式的纯函数层（core/supermode.py）。

夹具是**手写的 OCR 行**，形状与真实引擎一致：`(四点框, 文本)`，框是
左上/右上/右下/左下。手写而不是截图，是因为这里测的是"规则"——真实坐标
在真机验收里量，规则错了不该等真机才发现。
"""

import unittest

import numpy as np

from core import supermode as sm


def box(x0, y0, x1, y1):
    """四点框：左上 → 右上 → 右下 → 左下。"""
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


class NormalizeTest(unittest.TestCase):
    def test_full_width_and_spaces_fold_together(self):
        self.assertEqual(sm.normalize("　我的 任务（3）"), "我的任务(3)")
        self.assertEqual(sm.normalize("ＡＢＣ"), "abc")

    def test_fold_keeps_spaces_for_progress_regex(self):
        self.assertEqual(sm.fold("3 / 10"), "3 / 10")
        self.assertEqual(sm.normalize("3 / 10"), "3/10")


class FindTextTest(unittest.TestCase):
    def test_exact_beats_partial(self):
        lines = [
            (box(40, 900, 500, 950), "我的任务列表"),
            (box(40, 300, 400, 350), "我的任务"),
        ]
        pos, text = sm.find_text(lines, "我的任务")
        self.assertEqual(text, "我的任务")
        self.assertAlmostEqual(pos[0], 220.0)      # (40+400)/2
        self.assertAlmostEqual(pos[1], 325.0)      # (300+350)/2

    def test_full_width_and_space_differences_still_match(self):
        lines = [(box(10, 10, 110, 60), "学习 强行")]
        hit = sm.find_text(lines, "学习强行")
        self.assertIsNotNone(hit)

    def test_partial_hit_when_nothing_starts_with_it(self):
        lines = [(box(10, 400, 300, 450), "进入信息技术部页面")]
        hit = sm.find_text(lines, "信息技术部")
        self.assertEqual(hit[1], "进入信息技术部页面")

    def test_same_word_takes_the_upper_one(self):
        lines = [
            (box(10, 800, 200, 850), "我的任务"),
            (box(10, 200, 200, 250), "我的任务"),
        ]
        pos, _text = sm.find_text(lines, "我的任务")
        self.assertAlmostEqual(pos[1], 225.0)

    def test_missing_and_empty_query(self):
        self.assertIsNone(sm.find_text([], "我的任务"))
        self.assertIsNone(sm.find_text([(box(0, 0, 10, 10), "任务")], "  "))


class DashboardRowsTest(unittest.TestCase):
    # 一屏三行：两行有进度、一行是纯入口
    LINES = [
        (box(40, 300, 400, 350), "研发陪练"),
        (box(600, 305, 760, 350), "3/10"),
        (box(800, 300, 1000, 350), "前往答题"),
        (box(40, 400, 400, 450), "信息安全"),
        (box(600, 405, 760, 450), "10／10"),
        (box(800, 400, 1000, 450), "前往答题"),
        (box(40, 500, 400, 550), "合规知识"),
        (box(800, 500, 1000, 550), "去答题"),
    ]

    def test_rows_group_by_y_and_parse_progress(self):
        rows = sm.dashboard_rows(self.LINES)
        self.assertEqual(len(rows), 3)
        self.assertEqual([sm.progress_text(r) for r in rows],
                         ["3/10", "10/10", "?"])
        self.assertIn("研发陪练", rows[0].text)
        self.assertEqual(rows[0].done, 3)
        self.assertEqual(rows[0].total, 10)

    def test_action_button_is_the_right_most_hit(self):
        rows = sm.dashboard_rows(self.LINES)
        self.assertIsNotNone(rows[0].action)
        self.assertGreater(rows[0].action[0], 800)
        self.assertIsNotNone(rows[2].action)      # “去答题”也算动作

    def test_row_keeps_items_in_left_to_right_order(self):
        rows = sm.dashboard_rows(self.LINES)
        texts = [t for _b, t in rows[0].items]
        self.assertEqual(texts[0], "研发陪练")
        self.assertEqual(texts[-1], "前往答题")

    def test_progress_with_spaces_around_slash(self):
        lines = [(box(40, 300, 300, 350), "研发陪练"),
                 (box(320, 300, 480, 350), "3 / 10")]
        rows = sm.dashboard_rows(lines)
        self.assertEqual((rows[0].done, rows[0].total), (3, 10))

    def test_row_gap_is_adjustable(self):
        # 两行相差 60px：默认 40 聚不成一行，放宽到 70 就并成一行
        lines = [(box(40, 300, 300, 350), "研发陪练"),
                 (box(600, 360, 760, 410), "3/10")]
        self.assertEqual(len(sm.dashboard_rows(lines)), 2)
        merged = sm.dashboard_rows(lines, row_gap=70)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].done, 3)


class PickPendingTest(unittest.TestCase):
    def test_first_unfinished_row_wins(self):
        rows = sm.dashboard_rows(DashboardRowsTest.LINES)
        picked = sm.pick_pending(rows)
        self.assertEqual(picked.done, 3)
        self.assertIn("研发陪练", picked.text)

    def test_all_finished_yields_none(self):
        rows = [sm.Row(y=300, text="研发陪练 10/10", done=10, total=10),
                sm.Row(y=400, text="信息安全 5/5", done=5, total=5)]
        self.assertIsNone(sm.pick_pending(rows))

    def test_progress_rows_beat_plain_entries(self):
        # 第二条是“纯入口”行（有按钮没进度），但有进度的未完成行优先
        rows = [sm.Row(y=300, text="合规知识 去答题", action=(900.0, 320.0)),
                sm.Row(y=400, text="研发陪练 3/10", done=3, total=10,
                       action=(900.0, 420.0))]
        self.assertEqual(sm.pick_pending(rows).done, 3)

    def test_plain_entry_when_no_progress_at_all(self):
        rows = [sm.Row(y=300, text="每日一练 去答题", action=(900.0, 320.0))]
        self.assertIs(sm.pick_pending(rows), rows[0])

    def test_progress_row_without_button_is_skipped(self):
        """答题页顶部的题号「1/5」也是“进度”，但它不带按钮，不能当成任务。

        真机验收（S7.1）就这么撞上了：当前页是答题页时，`pick_pending`
        把「1单选题 1/5」挑了出来。仪表盘每行都有「前往答题」，没按钮的
        行不是仪表盘行，跳过去才安全。
        """
        rows = sm.dashboard_rows([
            (box(120, 340, 220, 392), "1单选题"),
            (box(900, 340, 1020, 392), "1/5"),
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].done, 1)
        self.assertIsNone(sm.pick_pending(rows))
        # 放宽到不要求按钮时仍能选中，说明只是“跳过”而不是“读不出”
        self.assertIs(sm.pick_pending(rows, require_action=False), rows[0])

    def test_row_flags(self):
        self.assertTrue(sm.Row(y=1, text="a", done=3, total=3).finished)
        self.assertFalse(sm.Row(y=1, text="a", done=2, total=3).finished)
        self.assertFalse(sm.Row(y=1, text="a").finished)
        self.assertTrue(sm.Row(y=1, text="a").pending is False)


class DHashTest(unittest.TestCase):
    def _frame(self, left, right):
        """左半与右半亮度不同的两色图；left/right 改变整体明暗分布。"""
        img = np.zeros((80, 80, 3), dtype="uint8")
        img[:, :40] = left
        img[:, 40:] = right
        return img

    def test_same_frame_is_zero_distance(self):
        frame = self._frame(10, 240)
        self.assertEqual(sm.distance(sm.dhash(frame), sm.dhash(frame)), 0)
        self.assertTrue(sm.is_stable(sm.dhash(frame), sm.dhash(frame)))

    def test_inverted_frame_is_far(self):
        left = sm.dhash(self._frame(10, 240))
        right = sm.dhash(self._frame(240, 10))
        self.assertGreater(sm.distance(left, right), sm.STABLE_DISTANCE)
        self.assertFalse(sm.is_stable(left, right))

    def test_flat_colors_have_no_bits(self):
        flat = np.full((40, 40, 3), 128, dtype="uint8")
        self.assertEqual(sm.dhash(flat), 0)

    def test_distance_is_symmetric_and_bounded(self):
        a, b = 0b1010, 0b0110
        self.assertEqual(sm.distance(a, b), sm.distance(b, a))
        self.assertEqual(sm.distance(a, b), 2)
        self.assertLessEqual(sm.distance(0, (1 << 64) - 1), 64)

    def test_tiny_change_stays_stable(self):
        base = self._frame(10, 240)
        tweaked = base.copy()
        tweaked[0:8, 0:8] = 200          # 角上一小块变化，像时间数字在跳
        self.assertTrue(sm.is_stable(sm.dhash(base), sm.dhash(tweaked)))


class LooksLoadingTest(unittest.TestCase):
    """“加载中...”是静止画面，dHash 判稳也挡不住，得靠词表。"""

    def test_loading_text_is_caught(self):
        self.assertTrue(sm.looks_loading([(box(500, 1200, 700, 1250), "加载中...")]))
        self.assertTrue(sm.looks_loading([(box(0, 0, 10, 10), "请稍候")]))

    def test_spaces_do_not_save_it(self):
        self.assertTrue(sm.looks_loading([(box(0, 0, 10, 10), "加 载 中")]))

    def test_normal_page_is_not_loading(self):
        self.assertFalse(sm.looks_loading([
            (box(40, 300, 400, 350), "研发陪练"),
            (box(600, 305, 760, 350), "3/10"),
        ]))
        self.assertFalse(sm.looks_loading([]))
        self.assertFalse(sm.looks_loading(None))


class CardsTest(unittest.TestCase):
    """「我的任务」页的卡片层。

    夹具是 2026-11-30 真机（1080×2310）那一屏的 **39 行 OCR 原文与坐标**
    （`_build/dashboard_probe.txt`），只把框换成以该中心点为中心的 20×10 小框。
    这一页不是 `3/10` 进度，而是“标题+按钮 / 表头 / 数值”三行一张卡——
    真机上「重点业务」的 65 就是这么读出来的。
    """

    LINES = [
        (201, 66, "15:42"),
        (262, 193, "我的任务"),
        (169, 422, "任务总览"),
        (370, 422, "已达标"),
        (845, 492, "LCCCO"),
        (117, 551, "4 /4."),
        (237, 678, "总体完成率100.00%"),
        (168, 858, "风险传导"),
        (913, 858, "前往答题>"),
        (356, 982, "任务目标"),
        (528, 982, "已练习"),
        (694, 982, "超目标"),
        (852, 982, "完成率"),
        (510, 1050, "22"),
        (314, 1050, "20"),
        (908, 1050, "110.00%"),
        (914, 1231, "前往答题>"),
        (168, 1233, "重点业务"),
        (354, 1355, "任务目标"),
        (852, 1355, "完成率"),
        (691, 1355, "超目标"),
        (532, 1356, "已练习"),
        (511, 1425, "65"),
        (315, 1425, "50"),
        (908, 1425, "130.00%"),
        (913, 1606, "前往答题>"),
        (168, 1607, "科技法规"),
        (530, 1728, "已练习"),
        (852, 1728, "完成率"),
        (354, 1730, "任务目标"),
        (692, 1730, "超目标"),
        (315, 1799, "50"),
        (511, 1799, "84"),
        (908, 1800, "168.00%"),
        (168, 1981, "研发陪练"),
        (336, 2127, "已练习"),
        (523, 2128, "完成率"),
        (555, 2196, "100.00%"),
        (331, 2196, "332"),
    ]

    def lines(self, drop=()):
        out = []
        for cx, cy, text in self.LINES:
            if text in drop:
                continue
            out.append((box(cx - 10, cy - 5, cx + 10, cy + 5), text))
        return out

    def test_three_cards_from_real_screen(self):
        got = sm.cards(self.lines())
        self.assertEqual([card.title for card in got],
                         ["风险传导", "重点业务", "科技法规"])

    def test_metrics_follow_header_columns(self):
        risk, light, rules = sm.cards(self.lines())
        self.assertEqual((risk.target, risk.practiced, risk.rate), (20, 22, 110.0))
        self.assertEqual((light.target, light.practiced, light.rate), (50, 65, 130.0))
        self.assertEqual((rules.target, rules.practiced, rules.rate), (50, 84, 168.0))

    def test_next_card_numbers_do_not_leak(self):
        """「研发陪练」在屏底只露出数值行，332 不能算到「科技法规」头上。"""
        _risk, _light, rules = sm.cards(self.lines())
        self.assertEqual(rules.practiced, 84)
        self.assertEqual(rules.target, 50)

    def test_title_drops_button_and_arrow(self):
        for card in sm.cards(self.lines()):
            self.assertNotIn("前往答题", card.title)
            self.assertNotIn(">", card.title)

    def test_action_points_at_button(self):
        risk = sm.cards(self.lines())[0]
        self.assertEqual(risk.action, (913.0, 858.0))

    def test_summary_is_readable(self):
        light = sm.cards(self.lines())[1]
        self.assertEqual(light.summary(), "重点业务 50/65 130.0%")
        self.assertEqual(light.headroom, 0)

    def test_pick_lightest_skips_essay_and_takes_fewest(self):
        got = sm.pick_lightest(sm.cards(self.lines()))
        self.assertEqual(got.title, "重点业务")
        self.assertEqual(got.practiced, 65)

    def test_without_skip_the_essay_card_wins(self):
        """不跳简答时「风险传导」22 题最少——说明跳过规则确实在起作用。"""
        got = sm.pick_lightest(sm.cards(self.lines()), skip_words=())
        self.assertEqual(got.title, "风险传导")

    def test_all_skipped_returns_none(self):
        got = sm.pick_lightest(sm.cards(self.lines()),
                               skip_words=("风险传导", "重点业务", "科技法规"))
        self.assertIsNone(got)

    def test_unknown_practiced_sorts_last(self):
        plain = sm.Card(title="无数据", y=100, action=(10.0, 10.0))
        light = sm.Card(title="重点业务", y=200, action=(10.0, 20.0), practiced=65)
        self.assertIs(sm.pick_lightest([plain, light]), light)

    def test_no_action_cards_are_not_picked(self):
        """屏底那张「研发陪练」没有按钮，不能选它。"""
        got = sm.cards(self.lines())
        self.assertNotIn("研发陪练", [card.title for card in got])


class QuizPageTest(unittest.TestCase):
    """交接判据：点完「前往答题」要先确认站在答题页上。

    夹具来自真机（`_build/dashboard_live_check.txt`）：题型标签被 OCR 读成
    「|单选题」（前面多了竖线），`find_text` 用“包含”照样命中。
    """

    def test_single_choice_with_progress(self):
        got = sm.quiz_page([
            (box(160, 340, 175, 392), "|单选题"),
            (box(940, 340, 980, 392), "1/5"),
            (box(300, 520, 800, 560), "[题目：]人民币单位协定存款"),
        ])
        self.assertEqual(got, ("单选题", 1, 5))

    def test_multi_choice_is_recognized(self):
        got = sm.quiz_page([
            (box(160, 340, 360, 392), "多选题"),
            (box(940, 340, 990, 392), "3/10"),
        ])
        self.assertEqual(got, ("多选题", 3, 10))

    def test_dashboard_is_not_a_quiz_page(self):
        self.assertIsNone(sm.quiz_page(CardsTest().lines()))
        self.assertIsNone(sm.quiz_page([]))

    def test_missing_progress_still_identifies_kind(self):
        got = sm.quiz_page([(box(160, 340, 360, 392), "判断题")])
        self.assertEqual(got, ("判断题", None, None))


class StepTextTest(unittest.TestCase):
    """步骤链的两种表示：`steps`（dict 列表）⇄ 一行字。"""

    def test_steps_to_text_takes_both_shapes(self):
        self.assertEqual(sm.steps_to_text([{"find": "学习强行"},
                                           {"find": "信息技术部"}]),
                         "学习强行 → 信息技术部")
        self.assertEqual(sm.steps_to_text(["A", "B"]), "A → B")

    def test_steps_to_text_skips_blank_entries(self):
        self.assertEqual(sm.steps_to_text([{"find": " "}, {"find": "B"}, None]),
                         "B")
        self.assertEqual(sm.steps_to_text(None), "")

    def test_split_steps_accepts_every_separator(self):
        expected = ["学习强行", "信息技术部", "我的任务"]
        for text in ("学习强行 → 信息技术部 → 我的任务",
                     "学习强行->信息技术部->我的任务",
                     "学习强行 / 信息技术部 / 我的任务",
                     "学习强行|信息技术部|我的任务",
                     "学习强行、信息技术部、我的任务",
                     "学习强行;信息技术部;我的任务",
                     "学习强行,信息技术部,我的任务",
                     "学习强行\n信息技术部\n我的任务",
                     "学习强行＞信息技术部＞我的任务"):     # 全角箭头 NFKC 折成 >
            self.assertEqual(sm.split_steps(text), expected, text)

    def test_split_steps_drops_empty_parts(self):
        self.assertEqual(sm.split_steps("  A → → B →  "), ["A", "B"])
        self.assertEqual(sm.split_steps(""), [])
        self.assertEqual(sm.split_steps(None), [])

    def test_split_steps_does_not_dedupe(self):
        """同一条链里连着点两次同一个词是合理的（返回再进去）。"""
        self.assertEqual(sm.split_steps("A → B → A"), ["A", "B", "A"])

    def test_split_steps_caps_at_max(self):
        text = " → ".join("第%d步" % i for i in range(12))
        self.assertEqual(len(sm.split_steps(text)), sm.MAX_STEPS)


class ConfigTest(unittest.TestCase):
    """`params.supermode` 归一化：受管键填全，手改键原样留着。"""

    def test_missing_section_gets_defaults(self):
        for raw in (None, {}, "nope", []):
            got = sm.normalize_config(raw)
            # S10：默认就开着超能模式、走 CDP、包名用默认（数智江南）
            self.assertTrue(got["enabled"])
            self.assertEqual(got["app_name"], "数智江南")
            self.assertEqual(got["package"], sm.DEFAULT_PACKAGE)
            self.assertEqual([step["find"] for step in got["steps"]],
                             list(sm.DEFAULT_STEPS))
            self.assertEqual(got["data_source"], "cdp")

    def test_unmanaged_keys_survive(self):
        """`expand_depth` / `max_refresh` 留给 S7.6，这里不许抹掉。"""
        got = sm.normalize_config({"enabled": True, "expand_depth": 2,
                                   "max_refresh": 3})
        self.assertTrue(got["enabled"])
        self.assertEqual(got["expand_depth"], 2)
        self.assertEqual(got["max_refresh"], 3)

    def test_steps_accept_three_notations(self):
        as_dicts = sm.normalize_config({"steps": [{"find": "A"},
                                                  {"find": "B"}]})
        as_strings = sm.normalize_config({"steps": ["A", "B"]})
        as_line = sm.normalize_config({"steps": "A → B"})
        for got in (as_dicts, as_strings, as_line):
            self.assertEqual(got["steps"], [{"find": "A"}, {"find": "B"}])

    def test_empty_step_chain_falls_back_to_default(self):
        """删空步骤链不合法：回默认三步，绝不产出空链。"""
        for raw in ([], "", "   ", [{"find": ""}], ["  "]):
            got = sm.normalize_config({"steps": raw})
            self.assertEqual([step["find"] for step in got["steps"]],
                             list(sm.DEFAULT_STEPS), repr(raw))

    def test_steps_capped_and_trimmed(self):
        got = sm.normalize_config({"steps": [{"find": "  A  "}] * 10})
        self.assertEqual(got["steps"], [{"find": "A"}] * sm.MAX_STEPS)

    def test_data_source_is_whitelisted(self):
        self.assertEqual(sm.normalize_config({"data_source": "CDP"})
                         ["data_source"], "cdp")
        # 认不出的值回默认通道（S10 起默认是 cdp）
        self.assertEqual(sm.normalize_config({"data_source": "socket"})
                         ["data_source"], sm.DEFAULT_SOURCE)
        self.assertEqual(sm.normalize_config({"data_source": None})
                         ["data_source"], sm.DEFAULT_SOURCE)
        self.assertEqual(sm.normalize_config({"data_source": "ocr"})
                         ["data_source"], "ocr")

    def test_flag_and_text_tolerate_hand_edits(self):
        self.assertTrue(sm.normalize_config({"enabled": "on"})["enabled"])
        self.assertFalse(sm.normalize_config({"enabled": "no"})["enabled"])
        # 认不出的值回默认（S10 起默认开着）
        self.assertTrue(sm.normalize_config({"enabled": "whatever"})["enabled"])
        self.assertEqual(sm.normalize_config({"app_name": "  "})["app_name"],
                         "数智江南")
        self.assertEqual(sm.normalize_config({"package": " cn.x "})["package"],
                         "cn.x")

    def test_normalized_config_is_idempotent(self):
        once = sm.normalize_config({"steps": "A、B", "data_source": "cdp"})
        self.assertEqual(sm.normalize_config(once), once)

    def test_step_words_reads_entries(self):
        got = sm.normalize_config({"steps": [{"find": "A"}, {"find": "B"}]})
        self.assertEqual(sm.step_words(got), ["A", "B"])
        self.assertEqual(sm.step_words(None), list(sm.DEFAULT_STEPS))


class AutoLimitTest(unittest.TestCase):
    """S10：超能模式的自动上限 = 未答数量上浮 10%。

    卡上的数字来自 `Card(target, practiced)`；读不到目标就返回 0（=不设上限），
    由 `Session` 退回手动上限。
    """

    def test_pending_gets_ten_percent_headroom(self):
        self.assertEqual(6, sm.auto_limit(5, 0))        # 5 × 1.1 = 5.5 → 6
        self.assertEqual(11, sm.auto_limit(10, 0))
        self.assertEqual(2, sm.auto_limit(1, 0))        # 1 × 1.1 = 1.1 → 2（上浮取整）

    def test_practiced_is_deducted(self):
        self.assertEqual(6, sm.auto_limit(10, 5))       # 5 × 1.1 = 5.5 → 6
        self.assertEqual(1, sm.auto_limit(10, 10))      # 都练过了也留 1 题
        self.assertEqual(1, sm.auto_limit(10, 20))      # 超额不返回 0

    def test_unknown_target_means_no_limit(self):
        for target in (None, 0, -3, "abc"):
            self.assertEqual(0, sm.auto_limit(target, 0), repr(target))

    def test_unreadable_practiced_counts_as_zero(self):
        self.assertEqual(11, sm.auto_limit(10, None))
        self.assertEqual(11, sm.auto_limit(10, "x"))
        self.assertEqual(11, sm.auto_limit("10", "0"))


if __name__ == "__main__":
    unittest.main()
