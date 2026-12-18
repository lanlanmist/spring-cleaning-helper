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


class InferredTarget20261203Test(unittest.TestCase):
    """2026-12-03 真机：「科技法规」数值行的目标格漏读，只剩 16 与 32.00%。

    日志打出 `科技法规 ?/16 32.0%`，随后这张卡被判“读不到任务目标”跳过——
    明明还差 34 题。完成率就是「已练习 / 目标」，16 / 32.0% = 50，与上一轮
    同一张卡读到的 50 一致；坐标取自真机那一屏（1080×2310）。
    """

    ROWS = [
        (168, 1607, "科技法规"),
        (913, 1606, "前往答题>"),
        (354, 1728, "任务目标"),
        (530, 1728, "已练习"),
        (692, 1728, "距目标"),
        (852, 1728, "完成率"),
        (511, 1799, "16"),
        (692, 1799, "34"),
        (908, 1799, "32.00%"),
    ]

    def lines(self, patch=None):
        patch = patch or {}
        return [(box(x - 10, y - 5, x + 10, y + 5), patch.get(text, text))
                for x, y, text in self.ROWS]

    def test_missing_target_is_inferred_from_the_rate(self):
        card = sm.cards(self.lines())[0]
        self.assertEqual((card.target, card.practiced, card.rate), (50, 16, 32.0))
        self.assertTrue(card.inferred, "反推出来的目标要打标记")
        self.assertEqual(card.headroom, 34)
        self.assertIn("目标反推", card.summary())

    def test_without_the_gap_column_it_still_infers(self):
        rows = [row for row in self.lines() if row[1] != "34"]
        card = sm.cards(rows)[0]
        self.assertEqual(card.target, 50)
        self.assertTrue(card.inferred)

    def test_zero_rate_is_not_guessed(self):
        card = sm.cards(self.lines({"32.00%": "0.00%"}))[0]
        self.assertIsNone(card.target)
        self.assertIn("?/16", card.summary())

    def test_a_rate_that_does_not_add_up_is_left_unknown(self):
        """16 / 33% = 48.48，取整 48 重算是 33.33%，对不上就不猜。"""
        card = sm.cards(self.lines({"32.00%": "33.00%"}))[0]
        self.assertIsNone(card.target)

    def test_a_gap_that_contradicts_the_rate_blocks_it(self):
        """完成率那格读花时，「距目标」能把它挡住：50 - 16 应该是 34，不是 40。"""
        card = sm.cards(self.lines({"34": "40"}))[0]
        self.assertIsNone(card.target)


class AggregateDimension20261204Test(unittest.TestCase):
    """2026-12-04 真机：大科目的完成率是**科目维度**，不能与题目数互换。

    `_build/s20_live/phone_after1.png`（1440×3200，退到「我的任务」那一屏）里
    「研发陪练」只有两列：

        研发陪练
        已练习  完成率
        138     33.33%

    33.33% 是「已完成小科目数 / 小科目总数」，138 是各小科目题数累加。两者相除
    `138 × 100 / 33.33 = 414`，看着自洽（回代 33.3333%，差 0.0033），其实是假数。
    所以这种汇总行的数字不能读进任何卡片，S19 的反推也不能在它身上开火。

    这里把最危险的那一刻摆出来：「科技法规」的数值行**整行漏读**，紧随其后的
    就是「研发陪练」的汇总行，两者相距 261px（< `METRIC_ROW_GAP` = 300）。
    """

    ROWS = [
        (224, 2133, "科技法规"),
        (1216, 2133, "前往答题>"),
        (457, 2299, "任务目标"),
        (698, 2299, "已练习"),
        (919, 2299, "超目标"),
        (1137, 2299, "完成率"),
        # ← 科技法规的 50 / 51 / 1 / 102.00% 这一行没读到
        (224, 2450, "研发陪练"),
        (433, 2560, "已练习"),
        (659, 2560, "完成率"),
        (421, 2630, "138"),
        (706, 2630, "33.33%"),
    ]

    def lines(self):
        return [(box(x - 10, y - 5, x + 10, y + 5), text)
                for x, y, text in self.ROWS]

    def test_the_numbers_would_look_plausible_if_they_were_mixed(self):
        """这正是要挡住的组合：两个不同维度的数相除，结果自洽但是假数。"""
        self.assertEqual(sm._infer_target(138, 33.33), 414)

    def test_subject_level_summary_is_not_read_into_the_card(self):
        tech = sm.cards(self.lines())[0]
        self.assertEqual(tech.title, "科技法规")
        self.assertIsNone(tech.practiced, "138 是整组的题数累加，不是这科的")
        self.assertIsNone(tech.rate, "33.33% 是科目完成率，不是这科的完成率")
        self.assertTrue(tech.aggregate)

    def test_no_target_is_inferred_from_the_subject_level_summary(self):
        tech = sm.cards(self.lines())[0]
        self.assertIsNone(tech.target)
        self.assertFalse(tech.inferred)
        self.assertNotIn("414", tech.summary())
        self.assertIn("科目维度", tech.summary())

    def test_the_group_title_itself_is_still_not_a_card(self):
        cards = sm.cards(self.lines())
        self.assertEqual([card.title for card in cards], ["科技法规"])
        self.assertIsNotNone(cards[0].action)

    def test_own_numbers_win_over_the_group_summary(self):
        """数值行读到一半（只剩 51 / 1 / 102.00%）时，卡上还是它自己的数。

        这时不许打 `aggregate`——否则 S19 的反推会被一起挡掉，明明能推的卡
        又变成“读不到任务目标”。（50 < 51，反推本身也会被 `_infer_target`
        的“目标不能小于已练习”挡住，所以 target 仍为空，但来源不同。）
        """
        rows = self.ROWS[:6] + [(669, 2391, "51"), (860, 2387, "1"),
                                (1210, 2391, "102.00%")] + self.ROWS[6:]
        lines = [(box(x - 10, y - 5, x + 10, y + 5), text)
                 for x, y, text in rows]
        tech = sm.cards(lines)[0]
        self.assertEqual((tech.practiced, tech.rate, tech.gap), (51, 102.0, 1))
        self.assertFalse(tech.aggregate)
        self.assertNotIn(138, [card.practiced for card in sm.cards(lines)])


class LiveCards20261202Test(unittest.TestCase):
    """2026-12-02 真机那一屏：「重点业务」的表头被 OCR 并成了两格。

        重点业务            前往答题>
        任务目标．已练习   超目标．完成率        ← 两格，不是四格
        50        56        112.00%              ← 超目标那个 6 这次没认出来

    旧实现每格只认第一个指标词，「已练习」整列就消失了：50 和 56 都被对到
    「任务目标」上、56 把 50 盖掉，日志写成“重点业务 56 / ?”，于是这张已经
    112% 的卡又被选去刷了一遍（用户 2026-12-02 反馈）。S15 起按字宽把并格的
    表头切回去，数值行还有“从左到右”的兜底。

    行是 `_build/s14_live/_probe_cards.txt` 里的真机 OCR 原文与中心点（1080×2310），
    并格的表头按真实宽度 ~300px 建框——切分靠的就是这个宽度。
    """

    ROWS = [
        (261, 193, "我的任务", 20),
        (168, 858, "风险传导", 20),
        (913, 858, "前往答题>", 20),
        (369, 982, "任务目标", 20),
        (530, 982, "已练习", 20),
        (698, 982, "距目标", 20),
        (858, 982, "完成率", 20),
        (314, 1050, "20", 20),
        (498, 1049, "0", 20),
        (674, 1050, "20", 20),
        (882, 1050, "0.00%", 20),
        (168, 1233, "重点业务", 20),
        (914, 1232, "前往答题>", 20),
        (434, 1355, "任务目标．已练习", 300),
        (773, 1356, "超目标．完成率", 300),
        (315, 1425, "50", 20),
        (510, 1424, "56", 20),
        (908, 1425, "112.00%", 20),
        (168, 1607, "科技法规", 20),
        (913, 1606, "前往答题>", 20),
        (354, 1729, "任务目标", 20),
        (530, 1730, "已练习", 20),
        (692, 1730, "超目标", 20),
        (852, 1730, "完成率", 20),
        (315, 1799, "50", 20),
        (510, 1800, "92", 20),
        (909, 1800, "184.00%", 20),
    ]

    def lines(self, patch=None):
        """`patch` 按中心点换掉某几行的 (文本, 宽度)，用来造“表头缺列”的变体。"""
        patch = patch or {}
        out = []
        for cx, cy, text, width in self.ROWS:
            text, width = patch.get((cx, cy), (text, width))
            out.append((box(cx - width // 2, cy - 5, cx + width // 2, cy + 5), text))
        return out

    def test_merged_header_still_reads_both_numbers(self):
        _risk, light, _rules = sm.cards(self.lines())
        self.assertEqual((light.target, light.practiced, light.rate),
                         (50, 56, 112.0))
        self.assertEqual(light.summary(), "重点业务 50/56 112.0%")

    def test_other_cards_on_the_same_screen_are_untouched(self):
        risk, _light, rules = sm.cards(self.lines())
        self.assertEqual((risk.target, risk.practiced, risk.rate,
                          risk.gap, risk.over), (20, 0, 0.0, 20, False))
        self.assertEqual((rules.target, rules.practiced, rules.rate),
                         (50, 92, 184.0))

    def test_over_target_counts_as_finished(self):
        _risk, light, rules = sm.cards(self.lines())
        self.assertTrue(light.finished)
        self.assertEqual(light.finish_note(), "已练习 56 / 目标 50，完成率 112.0%")
        self.assertTrue(rules.finished)

    def test_missing_practiced_column_falls_back_to_number_order(self):
        """表头把「已练习」整列读丢时，50/56 按从左到右认——旧实现就死在这一步。"""
        patch = {(434, 1355): ("任务目标", 20), (773, 1356): ("超目标", 20)}
        light = sm.cards(self.lines(patch))[1]
        self.assertEqual((light.target, light.practiced, light.rate),
                         (50, 56, 112.0))

    def test_missing_number_is_not_guessed_from_the_gap(self):
        """两列都在、只是「已练习」那格没认出来：不能把「距目标 8」当已练习。"""
        card = sm.Card(title="X", y=0)
        headers = [(369.0, "任务目标"), (530.0, "已练习"),
                   (698.0, "距目标"), (858.0, "完成率")]
        items = [(box(304, 1045, 324, 1055), "50"),
                 (box(664, 1045, 684, 1055), "8"),
                 (box(872, 1045, 892, 1055), "16.00%")]
        sm._read_metrics(card, headers, items)
        self.assertEqual((card.target, card.practiced, card.rate, card.gap),
                         (50, None, 16.0, 8))

    def test_rate_or_over_target_alone_can_prove_finished(self):
        """三条证据互相兜底：只剩完成率、或只剩「超目标」也能判达标。"""
        self.assertTrue(sm.Card(title="A", y=1, rate=112.0).finished)
        self.assertTrue(sm.Card(title="B", y=2, target=50, practiced=48,
                                gap=2, over=True).finished)
        self.assertFalse(sm.Card(title="C", y=3, target=50, practiced=48,
                                 rate=96.0).finished)


class GroupCardsTest(unittest.TestCase):
    """S11：2026-12-02 真机那一屏（`screenPNG/2026.12.02-raw`）的卡片层。

        科技法规            前往答题>
        任务目标 已练习 超目标 完成率
        50      92     42    184.00%
        研发陪练                          ← 大类名（没有按钮）
        已练习 完成率                      ← 这一类的汇总
        0      0.00%
        LINUX               前往答题>      ← 子科目标题行（按钮在这一行）
        0 / 60 题  完成率 0.00%           ← 子科目的进度在**下一行**
        PYTHON … VUE … HTML … JAVA … SQL …

    子科目要能拿到 `group="研发陪练"` 与 `target=60` / `practiced=0`，而且
    「研发陪练」的汇总不能盖掉「科技法规」的 92。
    """

    ROWS = [
        (168, 340, "科技法规"),
        (913, 340, "前往答题>"),
        (356, 460, "任务目标"),
        (528, 460, "已练习"),
        (694, 460, "超目标"),
        (852, 460, "完成率"),
        (315, 523, "50"),
        (511, 523, "92"),
        (694, 523, "42"),
        (908, 523, "184.00%"),
        (168, 700, "研发陪练"),
        (331, 840, "已练习"),
        (523, 840, "完成率"),
        (331, 910, "0"),
        (555, 910, "0.00%"),
        (168, 1075, "LINUX"),
        (913, 1075, "前往答题>"),
        (150, 1140, "0 / 60 题"),
        (700, 1140, "完成率 0.00%"),
        (168, 1295, "PYTHON"),
        (913, 1295, "前往答题>"),
        (150, 1360, "0 / 100 题"),
        (700, 1360, "完成率 0.00%"),
        (168, 1515, "VUE"),
        (913, 1515, "前往答题>"),
        (150, 1580, "0 / 100 题"),
        (700, 1580, "完成率 0.00%"),
        (168, 1735, "HTML"),
        (913, 1735, "前往答题>"),
        (150, 1800, "0 / 100 题"),
        (700, 1800, "完成率 0.00%"),
        (168, 1955, "JAVA"),
        (913, 1955, "前往答题>"),
        (150, 2020, "0 / 60 题"),
        (700, 2020, "完成率 0.00%"),
        (168, 2175, "SQL"),
        (913, 2175, "前往答题>"),
        (150, 2240, "0 / 80 题"),
        (700, 2240, "完成率 0.00%"),
    ]

    def lines(self, practiced=92):
        """`practiced` 换掉科技法规的已练习数，第三列与完成率跟着它一起变。

        真机上没做完时第三列是「距目标 8」，做多了是「超目标 42」，完成率
        按 已练习/目标 算。夹具必须三处一起改——只改数字会造出“已练习 42
        却 184%”这种真机上不存在的组合，而 S15 起达标判定会同时看完成率。
        """
        done = int(practiced)
        gap_word = "超目标" if done >= 50 else "距目标"
        gap = str(abs(done - 50))
        rate = "%.2f%%" % (done * 100.0 / 50)
        out = []
        for cx, cy, text in self.ROWS:
            if text == "92":
                text = str(done)
            elif text == "超目标":
                text = gap_word
            elif text == "42":
                text = gap
            elif text == "184.00%":
                text = rate
            out.append((box(cx - 10, cy - 5, cx + 10, cy + 5), text))
        return out

    def cards(self, practiced=92):
        return sm.cards(self.lines(practiced))

    def test_top_level_card_keeps_its_metrics(self):
        tech = self.cards()[0]
        self.assertEqual((tech.title, tech.group), ("科技法规", ""))
        self.assertEqual((tech.target, tech.practiced, tech.rate),
                         (50, 92, 184.0))

    def test_group_summary_does_not_overwrite_the_top_card(self):
        """大类自己的 `0 / 0.00%` 汇总不能盖掉前面那张卡的 92。"""
        tech = self.cards()[0]
        self.assertEqual((tech.target, tech.practiced), (50, 92))

    def test_subject_rows_carry_their_group_and_numbers(self):
        linux, python, _vue, _html, java, sql = self.cards()[1:]
        self.assertEqual(linux.label(), "研发陪练/LINUX")
        self.assertEqual((linux.target, linux.practiced, linux.rate),
                         (60, 0, 0.0))
        self.assertEqual((python.target, java.target, sql.target),
                         (100, 60, 80))
        self.assertEqual([card.group for card in self.cards()[1:]],
                         ["研发陪练"] * 6)

    def test_group_title_is_not_a_card(self):
        self.assertNotIn("研发陪练", [card.title for card in self.cards()])

    def test_subject_rows_are_clickable(self):
        for card in self.cards()[1:]:
            self.assertIsNotNone(card.action, card.title)

    def test_group_can_be_inherited_from_the_previous_screen(self):
        """滚过一屏后大类标题看不见了：调用方把大类名传进来照样认得。"""
        rows = [row for row in self.ROWS if row[1] >= 1075]   # 只剩子科目
        lines = [(box(cx - 10, cy - 5, cx + 10, cy + 5), text)
                 for cx, cy, text in rows]
        cards = sm.cards(lines, inherit_group="研发陪练")
        self.assertEqual([card.label() for card in cards][:2],
                         ["研发陪练/LINUX", "研发陪练/PYTHON"])


class LiveScrollTest(unittest.TestCase):
    """真机取证（2026-12-02，滚到「研发陪练」那一屏的**原始** OCR 行）。

    这一屏有三个坑，都是真机上真实出现的：

    - 页面标题「我的任务」也是纯标题行，不能当大类名；
    - `SQL` 被读成 `SQL:`（带冒号）；
    - `0./60题丨完成率0.00%`：数字与斜杠之间多了一个点，进度与「完成率」
      挤在同一格。

    行坐标是左上角（真机 dump 原样），高度按 30px 给足以聚行。
    """

    ROWS = [
        (141, 42, "10:58"),
        (573, 40, "% M 7 川 1004"),
        (155, 163, "我的任务"),
        (68, 269, "研发陪练"),
        (279, 421, "已练习"),
        (438, 418, "完成率"),
        (282, 488, "0"),
        (443, 484, "0.00%"),
        (65, 640, "LINUX"),
        (825, 644, "前往答题>"),
        (66, 721, "0/60题丨完成率0.00%"),
        (66, 873, "PYTHON"),
        (823, 873, "前往答题>"),
        (66, 954, "0/100题：完成率0.00%"),
        (63, 1103, "VUE"),
        (824, 1106, "前往答题>"),
        (69, 1188, "0/100题.！完成率0.00%"),
        (65, 1335, "HTML"),
        (824, 1333, "前往答题>"),
        (68, 1417, "0/100题完成率0.00%"),
        (64, 1566, "JAVA"),
        (824, 1566, "前往答题>"),
        (66, 1646, "0 /60题丨完成率0.00%"),
        (63, 1794, "SQL:"),
        (822, 1797, "前往答题>"),
        (66, 1880, "0./60题丨完成率0.00%"),
    ]

    def lines(self):
        return [(box(x, y, x + 120, y + 30), text) for x, y, text in self.ROWS]

    def test_page_title_is_not_a_group(self):
        """「我的任务」下面直接是卡片/大类，没有汇总行，不能当大类。"""
        groups = {card.group for card in sm.cards(self.lines())}
        self.assertEqual({"研发陪练"}, groups)

    def test_six_subjects_with_their_targets(self):
        got = [(card.title, card.target, card.practiced)
               for card in sm.cards(self.lines())]
        self.assertEqual(got, [("LINUX", 60, 0), ("PYTHON", 100, 0),
                               ("VUE", 100, 0), ("HTML", 100, 0),
                               ("JAVA", 60, 0), ("SQL", 60, 0)])

    def test_trailing_colon_is_stripped(self):
        sql = sm.cards(self.lines())[-1]
        self.assertEqual("SQL", sql.title)
        self.assertEqual("研发陪练/SQL", sql.label())

    def test_noise_rows_do_not_become_cards(self):
        titles = [card.title for card in sm.cards(self.lines())]
        self.assertNotIn("10:58", titles)
        self.assertNotIn("我的任务", titles)


class LiveMergedHeaderTest(unittest.TestCase):
    """真机取证（2026-12-02 同一屏，往上滚一点点）：误差更大的一次。

    - 「已练习」「完成率」被 OCR 并成**一个**框 `已练习完成率`；
    - 顶上还多出两行噪声（`7么`、`104.UV /0`）夹在页面标题与大类名之间；
    - `前往答题` 有时不带箭头，进度行里还夹着 `！`、`丨`、多余的点。

    大类名不能被这些噪声打掉：子科目得照样挂到「研发陪练」名下。
    """

    ROWS = [
        (138, 41, "11:02"),
        (571, 40, "* %@ 川 004"),
        (155, 163, "我的任务"),
        (478, 253, "7么"),
        (809, 249, "104.UV /0"),
        (66, 412, "研发陪练"),
        (280, 562, "已练习完成率"),
        (282, 633, "0"),
        (442, 629, "0.00%"),
        (65, 786, "LINUX"),
        (824, 788, "前往答题"),
        (68, 866, "0./60题！完成率0.00%"),
        (68, 1016, "PYTHON"),
        (824, 1018, "前往答题>"),
        (68, 1098, "0./100题：丨完成率0.00%"),
        (63, 1246, "VUE"),
        (823, 1248, "前往答题>"),
        (68, 1330, "0/100题.丨完成率0.00%"),
        (65, 1480, "HTML"),
        (822, 1478, "前往答题>"),
        (66, 1561, "0/100题.完成率0.00%"),
        (65, 1710, "JAVA"),
        (824, 1709, "前往答题·>"),
        (66, 1792, "0/60题完成率0.00%"),
        (64, 1941, "SQL"),
        (825, 1941, "前往答题>"),
        (65, 2022, "0/ 60题丨完成率0.00%"),
    ]

    def lines(self):
        return [(box(x, y, x + 120, y + 30), text) for x, y, text in self.ROWS]

    def test_group_survives_a_merged_header(self):
        groups = {card.group for card in sm.cards(self.lines())}
        self.assertEqual({"研发陪练"}, groups)

    def test_noise_between_title_and_group_is_ignored(self):
        titles = [card.title for card in sm.cards(self.lines())]
        self.assertEqual(titles, ["LINUX", "PYTHON", "VUE", "HTML",
                                  "JAVA", "SQL"])

    def test_progress_noise_still_parses(self):
        got = [(card.title, card.target) for card in sm.cards(self.lines())]
        self.assertIn(("LINUX", 60), got)
        self.assertIn(("SQL", 60), got)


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


class EssayPageTest(unittest.TestCase):
    """S22 简答聊天页的 OCR 判据：只用来兜底“按返回之后还赖在这一页吗”。"""

    def test_voice_bar_alone_is_enough(self):
        # 题干逐字生成时没有「下一题」，但底部「按住说话」在
        self.assertTrue(sm.essay_page([
            (box(60, 700, 900, 760), "[题目：]请说明风险传导的路径"),
            (box(600, 2900, 900, 2960), "按住说话"),
        ]))

    def test_title_plus_next_is_enough_when_text_mode_is_on(self):
        # 切到文字模式后「按住说话」不在了，靠标题与「下一题」认
        self.assertTrue(sm.essay_page([
            (box(300, 120, 800, 180), "风险传导陪练"),
            (box(1100, 2600, 1300, 2660), "下一题"),
        ]))

    def test_quiz_result_page_is_not_an_essay_page(self):
        """选择题判分页也有「下一题」，但没有「陪练」。"""
        self.assertFalse(sm.essay_page([
            (box(160, 340, 360, 392), "单选题"),
            (box(1100, 2600, 1300, 2660), "下一题"),
        ]))

    def test_dashboard_card_name_alone_is_not_enough(self):
        """任务列表里那张卡就叫「风险传导陪练」——只看标题会误判。"""
        self.assertFalse(sm.essay_page([
            (box(60, 1075, 700, 1130), "风险传导陪练"),
            (box(60, 1140, 500, 1190), "0 / 30 题"),
        ]))

    def test_empty_lines(self):
        self.assertFalse(sm.essay_page([]))
        self.assertFalse(sm.essay_page(None))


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
            # S10：默认就开着超能模式、走 CDP、包名用默认那个
            self.assertTrue(got["enabled"])
            # S13：应用名不再是配置项（日志念包名）
            self.assertNotIn("app_name", got)
            self.assertEqual(got["package"], sm.DEFAULT_PACKAGE)
            self.assertEqual([step["find"] for step in got["steps"]],
                             list(sm.DEFAULT_STEPS))
            self.assertEqual(got["data_source"], "cdp")
            # S11：刷题清单缺省就填用户给的那一串
            self.assertEqual(got["subjects"], sm.subjects.DEFAULT_TEXT)
            # S22：简答题清单缺省只有「风险传导」
            self.assertEqual(got["essay_subjects"],
                             sm.subjects.DEFAULT_ESSAY_TEXT)

    def test_empty_subject_list_is_kept(self):
        """显式空串 = 不筛选，不能被归一化改回默认清单。"""
        self.assertEqual(sm.normalize_config({"subjects": ""})["subjects"], "")
        self.assertEqual(sm.normalize_config({"subjects": None})["subjects"],
                         sm.subjects.DEFAULT_TEXT)
        self.assertEqual(sm.normalize_config({"subjects": 42})["subjects"],
                         sm.subjects.DEFAULT_TEXT)

    def test_empty_essay_list_means_no_essay(self):
        """S22：简答题清单显式留空 = 这一轮不刷简答题。"""
        self.assertEqual(sm.normalize_config({"essay_subjects": ""})
                         ["essay_subjects"], "")
        self.assertEqual(sm.normalize_config({"essay_subjects": None})
                         ["essay_subjects"], sm.subjects.DEFAULT_ESSAY_TEXT)
        self.assertEqual(sm.normalize_config({"essay_subjects": 42})
                         ["essay_subjects"], sm.subjects.DEFAULT_ESSAY_TEXT)
        self.assertEqual(sm.normalize_config({"essay_subjects": " [风险传导] "})
                         ["essay_subjects"], "[风险传导]")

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
        self.assertEqual(sm.normalize_config({"package": " cn.x "})["package"],
                         "cn.x")

    def test_legacy_app_name_is_dropped(self):
        """老 params.json 里的 `app_name`（S13 前写死的应用名）不再往下带。"""
        got = sm.normalize_config({"app_name": "某个软件名", "package": "cn.x"})
        self.assertNotIn("app_name", got)
        self.assertEqual(got["package"], "cn.x")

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
