# -*- coding: utf-8 -*-
"""选项文本抢救：真机 20261125 第二轮暴露的三类丢字。

1. 选项 A 的字母框没被识别，整行 "A:df -h" 落进题干区（q003）；
2. 字母框与正文读成一框，留下 ". D:free -m" / "．D：…" 的残渣（q001/q004/q006）；
3. 短选项 "C:无输出" 宽度不够，被当成水印窄框丢掉（q006）。

三类都用几何造页直接喂 quiz_parser，不依赖截图与 OCR。
"""

import unittest

from core.band import letters_continuous, needs_tail_probe, options_complete
from quiz_parser import (_append_text, _clean_option_text, is_noise,
                         parse_question_page)

W, H = 1080, 2310
MARKER_X = 114        # 字母框左沿（0.20×W=216 的竖带内）
TEXT_X = 222          # 选项正文左沿（竖带外，真机值）


def line(x0, y0, x1, y1, text):
    return ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], text)


def head(*question_lines, kind="单选题"):
    rows = [line(75, 336, 258, 366, kind),
            line(83, 501, 997, 531, question_lines[0])]
    for i, text in enumerate(question_lines[1:], start=1):
        rows.append(line(82, 501 + i * 70, 82 + 9 * len(text), 531 + i * 70, text))
    return rows


def tail(y):
    return [line(821, y, 1001, y + 30, "查看提示")]


class OrphanOptionTest(unittest.TestCase):
    """q003：A 的字母框丢失，只剩 "A:df -h" 被划进题干。"""

    def test_a_text_recovered_from_question_area(self):
        rows = head("[题目：]某服务器磁盘告警，以下哪个命令",
                    "能查看具体哪个目录占用最大？")
        rows += [line(TEXT_X, 726, TEXT_X + 171, 756, "A:df -h"),
                 line(TEXT_X, 893, TEXT_X + 251, 923, "B:du -sh /*"),
                 line(MARKER_X, 894, MARKER_X + 65, 924, "B."),
                 line(TEXT_X + 4, 1051, TEXT_X + 176, 1081, "C:ls -1 /"),
                 line(MARKER_X + 2, 1057, MARKER_X + 52, 1087, "C."),
                 line(112, 1215, 447, 1245, "D.. D:free -m")]
        rows += tail(1372)
        _q, options = parse_question_page(rows, W, H)
        self.assertEqual("df -h", options["A"]["text"])
        self.assertEqual("du -sh /*", options["B"]["text"])
        self.assertEqual("ls -1 /", options["C"]["text"])
        self.assertEqual("free -m", options["D"]["text"])


class QuestionTailTest(unittest.TestCase):
    """q017：A 行丢了字母框被划进题干，认领回选项后题干尾巴要削掉。"""

    def test_option_tail_removed(self):
        rows = head("[题目：]概念选择题：/srv目录的主要用途是什么？",
                    "A:存放用户主目录")
        rows += [line(TEXT_X, 893, TEXT_X + 251, 923, "B:存放系统配置文件"),
                 line(MARKER_X, 894, MARKER_X + 65, 924, "B."),
                 line(TEXT_X + 4, 1051, TEXT_X + 176, 1081, "C:存放服务数据"),
                 line(MARKER_X + 2, 1057, MARKER_X + 52, 1087, "C."),
                 line(112, 1215, 447, 1245, "D. D:存放临时文件")]
        rows += tail(1372)
        question, options = parse_question_page(rows, W, H)
        self.assertNotIn("存放用户主目录", question)
        self.assertIn("/srv目录的主要用途", question)
        self.assertEqual("存放用户主目录", options["A"]["text"])

    def test_question_kept_when_no_prefix(self):
        """题干末尾没有字母前缀就不动（宁可漏削，不误伤题面）。"""
        rows = head("[题目：]以下哪个命令能查看内核版本？", "请选择")
        rows += [line(MARKER_X, 726, MARKER_X + 65, 756, "A."),
                 line(TEXT_X, 726, TEXT_X + 120, 756, "请选择"),
                 line(MARKER_X, 893, MARKER_X + 65, 923, "B."),
                 line(TEXT_X, 893, TEXT_X + 120, 923, "请选择")]
        rows += tail(1050)
        question, _options = parse_question_page(rows, W, H)
        self.assertIn("请选择", question)


class ShortOptionTest(unittest.TestCase):
    """q006：A 字母框与正文同框、C 是 196px 的短文本。"""

    def test_narrow_option_with_prefix_kept(self):
        rows = head("[题目：]阅读下面的shell脚本代码：")
        rows += [line(110, 1396, 620, 1426, "A. . A:Directory exists"),
                 line(TEXT_X + 4, 1561, 809, 1591, "B:Directory does not exist"),
                 line(MARKER_X + 2, 1564, MARKER_X + 48, 1594, "B."),
                 line(TEXT_X + 4, 1719, 422, 1749, "C:无输出"),
                 line(111, 1881, 379, 1911, "D..D:错误")]
        rows += tail(2041)
        _q, options = parse_question_page(rows, W, H)
        self.assertEqual("Directory exists", options["A"]["text"])
        self.assertEqual("Directory does not exist", options["B"]["text"])
        self.assertEqual("无输出", options["C"]["text"])
        self.assertEqual("错误", options["D"]["text"])


class LetterGapTest(unittest.TestCase):
    """q001：只认到 A. 与 D. 两个字母框（B 无点、C 全丢），且首行文字比
    字母框高 7px。行距若直接拿 A→D 的 y 差当选项间距，会放大成三倍。"""

    def test_row_gap_fitted_by_letter_index(self):
        rows = head("[题目：]关于互联网账号管理，以下说法正", "确的有哪些？")
        rows += [line(230, 728, 914, 777, "账号密码需按《用户账号分配管"),
                 line(118, 735, 163, 772, "A."),
                 line(229, 796, 526, 848, "理细则》执行"),
                 line(235, 962, 914, 1007, "岗位调动员工需由人力资源部通"),
                 line(121, 972, 151, 1002, "B"),
                 line(230, 1028, 474, 1079, "知调整账号"),
                 line(233, 1195, 912, 1240, "账号所有人可临时借用他人账号"),
                 line(229, 1259, 429, 1315, "完成工作"),
                 line(234, 1427, 914, 1473, "信息技术部负责账号开通及初始"),
                 line(122, 1436, 164, 1467, "D."),
                 line(232, 1494, 431, 1546, "密码发放")]
        rows += tail(1648)
        _q, options = parse_question_page(rows, W, H)
        self.assertEqual("账号密码需按《用户账号分配管 理细则》执行",
                         options["A"]["text"])
        self.assertEqual("岗位调动员工需由人力资源部通 知调整账号",
                         options["B"]["text"])
        self.assertEqual("账号所有人可临时借用他人账号 完成工作",
                         options["C"]["text"])
        self.assertEqual("信息技术部负责账号开通及初始 密码发放",
                         options["D"]["text"])
        # 点击行也要对：B/C 不能落在 A/D 的槽位上
        ys = [options[c]["pos"][1] for c in "ABCD"]
        self.assertEqual(sorted(ys), ys)
        self.assertTrue(all(160 < b - a < 300 for a, b in zip(ys, ys[1:])))


class ShortOptionBackfillTest(unittest.TestCase):
    """q005（1125 第五轮）：C 的字母框全丢，正文 "退休返聘人员" 只有 295px，
    比 0.3 × 屏宽（324px）少 29px，被当成水印窄框丢了文本。"""

    def test_narrow_content_row_keeps_text(self):
        rows = head("[题目：]根据《江苏江南农村商业银行股份",
                    "有限公司计算机终端安全操作指引》，以",
                    "下哪些人员属于本指引的适用对象？")
        rows += [line(111, 801, 183, 835, "A:"),
                 line(228, 796, 526, 846, "本行正式员工"),
                 line(122, 972, 153, 1002, "B"),
                 line(231, 961, 913, 1011, "外包服务供应商派遣的第三方工"),
                 line(226, 1028, 379, 1058, "作人员"),
                 line(228, 1192, 523, 1242, "退休返聘人员"),
                 line(114, 1355, 475, 1385, "D.：本行实习生")]
        rows += tail(1510)
        _q, options = parse_question_page(rows, W, H)
        self.assertEqual("本行正式员工", options["A"]["text"])
        self.assertEqual("外包服务供应商派遣的第三方工 作人员",
                         options["B"]["text"])
        self.assertEqual("退休返聘人员", options["C"]["text"])
        self.assertEqual("本行实习生", options["D"]["text"])
        ys = [options[c]["pos"][1] for c in "ABCD"]
        self.assertEqual(sorted(ys), ys)
        self.assertTrue(all(120 < b - a < 300 for a, b in zip(ys, ys[1:])))


class FiveOptionTest(unittest.TestCase):
    """五选一宽容：题库目前是四选一，用户要求“做一点宽容”。

    字母上限是 A-H，齐备判定按“不少于 4 个”当下限，再靠末行探针补尾；
    parser 这边负责把“字母框丢了、正文还带 E: 前缀”的末位选项救回来。
    """

    @staticmethod
    def _page(letters, lost_marker=None):
        """造一个五选项页；lost_marker 指定哪个字母的字母框“丢了”。"""
        rows = head("[题目：]以下哪些项属于五选一的示例？", kind="多选题")
        for i, letter in enumerate(letters):
            y = 726 + i * 165
            if letter != lost_marker:
                rows.append(line(MARKER_X, y + 4, MARKER_X + 60, y + 34,
                                 letter + "."))
            prefix = letter + ":" if letter == lost_marker else ""
            rows.append(line(TEXT_X, y, TEXT_X + 300, y + 30,
                             f"{prefix}选项{letter}内容"))
        return rows + tail(726 + len(letters) * 165)

    def test_five_prefixed_options_kept(self):
        rows = self._page("ABCDE")
        _q, options = parse_question_page(rows, W, H)
        self.assertEqual(list("ABCDE"), sorted(options))
        for letter in "ABCDE":
            self.assertEqual(f"选项{letter}内容", options[letter]["text"])
        # 齐备判定认五个，且仍要探末行下方（怕还有 F）
        self.assertTrue(options_complete(options, "[多选题] …"))
        self.assertTrue(letters_continuous(options))
        self.assertTrue(needs_tail_probe("[多选题] …"))
        ys = [options[c]["pos"][1] for c in "ABCDE"]
        self.assertEqual(sorted(ys), ys)
        self.assertTrue(all(120 < b - a < 300 for a, b in zip(ys, ys[1:])))

    def test_fifth_option_recovered_from_text_prefix(self):
        """E 的字母框丢了，只剩 "E:选项E内容" 落在内容列。"""
        rows = self._page("ABCDE", lost_marker="E")
        _q, options = parse_question_page(rows, W, H)
        self.assertEqual(list("ABCDE"), sorted(options))
        self.assertEqual("选项E内容", options["E"]["text"])
        # 不能被就近归属并进 D
        self.assertEqual("选项D内容", options["D"]["text"])
        ys = [options[c]["pos"][1] for c in "ABCDE"]
        self.assertEqual(sorted(ys), ys)
        self.assertTrue(all(120 < b - a < 300 for a, b in zip(ys, ys[1:])))

    def test_fifth_option_recovered_with_slot_hint(self):
        """竖带只读出 A~D 时，同样靠正文前缀补 E。"""
        rows = self._page("ABCDE", lost_marker="E")
        slots = [("A", 726.0), ("B", 891.0), ("C", 1056.0), ("D", 1221.0)]
        _q, options = parse_question_page(rows, W, H, slot_hint=slots)
        self.assertEqual(list("ABCDE"), sorted(options))
        self.assertEqual("选项E内容", options["E"]["text"])

    def test_no_phantom_fifth_option(self):
        """末行下方没有带 E 前缀的行，就不许凭空造一个。"""
        rows = self._page("ABCD")
        _q, options = parse_question_page(rows, W, H)
        self.assertEqual(list("ABCD"), sorted(options))


class CleanOptionTextTest(unittest.TestCase):
    def test_double_prefix(self):
        self.assertEqual("free -m", _clean_option_text("D.. D:free -m"))

    def test_fullwidth_dot_prefix(self):
        self.assertEqual("所有人都可访问",
                         _clean_option_text("．D：所有人都可访问"))

    def test_colon_space_prefix(self):
        self.assertEqual("txt", _clean_option_text("： txt"))

    def test_dotfile_untouched(self):
        self.assertEqual(".NET 框架", _clean_option_text(".NET 框架"))

    # 下面三条来自 1125 第三轮真机：竖带字母旁的中点/引号被读进正文
    def test_middle_dot_prefix(self):
        self.assertEqual("显示当前操作系统的名称",
                         _clean_option_text("·B：显示当前操作系统的名称"))

    def test_quote_dot_prefix(self):
        self.assertEqual("RHEL", _clean_option_text('". D:RHEL'))

    def test_short_dash_option_kept(self):
        """短横开头的权限串是正文，不能被当成噪声削掉。"""
        self.assertEqual("-rwxr-xr-x", _clean_option_text("-rwxr-xr-x"))

    # 下面两条来自 1125 第四轮真机：字母框被 OCR 读成标点，残段留在行首
    def test_colon_residue_stripped(self):
        self.assertEqual("正确", _clean_option_text("：正确"))

    def test_comma_residue_stripped(self):
        self.assertEqual("要求用户单独查看SDK隐私政策",
                         _clean_option_text("，要求用户单独查看SDK隐私政策"))

    def test_ascii_dot_before_chinese_stripped(self):
        """q003（1125 第六轮）：判断题选项读成 ".正确"。"""
        self.assertEqual("正确", _clean_option_text(".正确"))
        self.assertEqual("错误", _clean_option_text("．错误"))

    def test_ascii_dot_before_latin_kept(self):
        """.NET 这类正文不能被当成残渣削掉。"""
        self.assertEqual(".NET 框架", _clean_option_text(".NET 框架"))


class NumericOptionTest(unittest.TestCase):
    """真机 2026-11-27 的 SQL 题：选项里的 5 位数字与折行尾数。

    题面自带代码块（SELECT * FROM employees WHERE salary > 10000;），
    选项 A:9000,11000,10500,9500,12000 / B:11000,10500,12000 /
    C:9000,9500 / D:10000。上一版有两个丢字：
    1. 水印正则用 \\b\\d{5,}\\b，含 11000/10500/12000/10000 的选项
       正文整行被当水印丢掉；
    2. A 的正文折成 "...9500,120" + "00"，"00" 因为"已出现在这段
       正文里"被跳过，尾数丢了。
    """

    def _page(self):
        rows = head("[题目：]执行以下SQL语句，查询结果将是", "什么？")
        rows += [line(82, 640, 876, 670, "假设employees表中salary列的值为："),
                 line(81, 710, 863, 740, "9000, 11000, 10500,9500,12000"),
                 line(MARKER_X, 867, MARKER_X + 57, 897, "A."),
                 line(230, 868, 960, 898, "A:9000,11000,10500,9500,120"),
                 line(223, 934, 294, 964, "00"),
                 line(MARKER_X, 1097, MARKER_X + 44, 1127, "B."),
                 line(230, 1097, 743, 1127, "B:11000,10500,12000"),
                 line(123, 1260, 150, 1290, "C"),
                 line(230, 1261, 524, 1291, "C:9000,9500"),
                 line(221, 1423, 420, 1453, "D:10000"),
                 line(119, 1424, 161, 1454, "D.")]
        return rows + tail(1576)

    def test_option_numbers_kept(self):
        _q, options = parse_question_page(self._page(), W, H)
        self.assertEqual("11000,10500,12000", options["B"]["text"])
        self.assertEqual("9000,9500", options["C"]["text"])
        self.assertEqual("10000", options["D"]["text"])

    def test_wrapped_tail_number_kept(self):
        _q, options = parse_question_page(self._page(), W, H)
        self.assertEqual("9000,11000,10500,9500,12000", options["A"]["text"])

    def test_same_result_with_band_slots(self):
        """竖带槽位路径（parse_page 的后手）也要给出同一份文本。"""
        _q, options = parse_question_page(self._page(), W, H,
                                          slot_hint=[("A", 868), ("B", 1097),
                                                     ("C", 1261), ("D", 1424)])
        self.assertEqual("9000,11000,10500,9500,12000", options["A"]["text"])
        self.assertEqual("11000,10500,12000", options["B"]["text"])

    def test_question_keeps_number_list(self):
        """题面里的数字列表不能被当成水印筛掉。"""
        question, _ = parse_question_page(self._page(), W, H)
        self.assertIn("9000, 11000, 10500,9500,12000", question)


class MultiRowOptionTest(unittest.TestCase):
    """真机 2026-11-27 整组回归：选项折成 3~4 行时的归属。

    SQL 选项在窄框里折行，一个选项能占四行。旧规则“归属到最近的锚点、
    距离不超过 row_gap×0.6”在两种情况下出错：

    1. C 折到第 4 行（第 2 题的 "gs;"）：距 C 的锚点 120px，距下一项 D
       的锚点只有 60px，于是被塞到 D 前面，导出成 "D. gs; D:SELECT …"；
    2. D 折到第 4 行（第 3 题的 "department"）：距 D 的锚点 150px，
       超出 0.6 倍行距，整行被丢掉。

    选项是自上而下的块，锚点到下一个锚点之间就是它的地盘。
    """

    def _page_with_long_c(self):
        rows = head("[题目：]在用户行为分析中，统计每日独立",
                    "访客数（UV）的SQL，正确写法是？")
        rows += [line(MARKER_X, 700, MARKER_X + 57, 730, "A."),
                 line(230, 700, 960, 730, "A:SELECT DATE(access_time),CO"),
                 line(230, 740, 960, 770, "UNT(DISTINCT user_id) FROM lo"),
                 line(230, 780, 960, 810, "gs GROUP BY DATE(access_tim"),
                 line(230, 820, 300, 850, "e);"),
                 line(MARKER_X, 1000, MARKER_X + 44, 1030, "B."),
                 line(230, 1000, 743, 1030, "B:SELECT access_time,COUNT(u"),
                 line(230, 1040, 700, 1070, "ser_id) FROM logs;"),
                 line(MARKER_X, 1240, MARKER_X + 44, 1270, "C."),
                 line(230, 1240, 960, 1270, "C:SELECT DATE(access_time),CO"),
                 line(230, 1280, 960, 1310, "UNT(user_id) OVER(PARTITION"),
                 line(230, 1320, 960, 1350, "BY DATE(access_time)) FROM lo"),
                 line(230, 1360, 300, 1390, "gs;"),
                 line(MARKER_X, 1420, MARKER_X + 44, 1450, "D."),
                 line(230, 1420, 960, 1450, "D:SELECT access_time,COUNT(D")]
        return rows + tail(1560)

    def test_fourth_row_stays_with_its_option(self):
        """C 的第 4 行 "gs;" 离 D 更近，但仍属于 C。"""
        _q, options = parse_question_page(self._page_with_long_c(), W, H)
        self.assertTrue(options["C"]["text"].endswith("FROM lo gs;"),
                        options["C"]["text"])
        self.assertTrue(options["D"]["text"].startswith("SELECT access_time"),
                        options["D"]["text"])

    def _page_with_long_d(self):
        rows = head("[题目：]某公司统计员工绩效时，需排除平",
                    "均分低于80的部门。正确的SQL写法是（）")
        rows += [line(MARKER_X, 760, MARKER_X + 57, 790, "A."),
                 line(230, 760, 960, 790, "A:SELECT department FROM sco"),
                 line(230, 800, 900, 830, "res GROUP BY department WHE"),
                 line(MARKER_X, 1040, MARKER_X + 44, 1070, "B."),
                 line(230, 1040, 960, 1070, "B:SELECT department FROM sco"),
                 line(MARKER_X, 1160, MARKER_X + 44, 1190, "C."),
                 line(230, 1160, 960, 1190, "C:SELECT department FROM sco"),
                 line(MARKER_X, 1340, MARKER_X + 44, 1370, "D."),
                 line(230, 1340, 960, 1370, "D:SELECT department FROM sc"),
                 line(230, 1390, 960, 1420, "ores GROUP BY department WH"),
                 line(230, 1440, 960, 1470, "ERE AVG(score) >= 80 ORDER BY"),
                 line(230, 1490, 430, 1520, "department")]
        return rows + tail(1640)

    def test_last_option_keeps_its_tail(self):
        """D 的第 4 行 "department" 超出旧半径，也要收回。"""
        _q, options = parse_question_page(self._page_with_long_d(), W, H)
        self.assertTrue(options["D"]["text"].endswith("ORDER BY department"),
                        options["D"]["text"])


class WatermarkNoiseTest(unittest.TestCase):
    """水印判定：只有整行纯长数字串才是水印（真机 2026-11-27）。"""

    def test_pure_long_digits_is_watermark(self):
        self.assertTrue(is_noise("20261127"))
        self.assertTrue(is_noise(" 12345  67890 "))

    def test_numbers_inside_text_kept(self):
        self.assertFalse(is_noise("9000, 11000, 10500,9500,12000"))
        self.assertFalse(is_noise("A:11000,10500,12000"))
        self.assertFalse(is_noise("9000"))      # 4 位不上水印阀
        self.assertTrue(is_noise("10000"))       # 整行就一串 5 位数字才算水印


class AppendTextTest(unittest.TestCase):
    """q002 的 "B.集"：字母框与正文首字连读，同一个字被拼了两遍。"""

    def test_duplicate_fragment_skipped(self):
        self.assertEqual("集中展示SDK名称和处理规则",
                         _append_text("集中展示SDK名称和处理规则", "集"))

    def test_first_fragment_kept(self):
        self.assertEqual("集", _append_text("", "集"))

    def test_new_fragment_appended(self):
        self.assertEqual("账号密码需按 理细则》执行",
                         _append_text("账号密码需按", "理细则》执行"))

    def test_long_repeat_appended(self):
        """长片段重复可能是真重复（选项内容本就这样写），不拦。"""
        self.assertEqual("没有任何输出 没有任何输出",
                         _append_text("没有任何输出", "没有任何输出"))

    def test_wrapped_number_joined_without_space(self):
        """折行的尾数接在数字后面："...120" + "00" → "...12000"。"""
        self.assertEqual("9000,11000,10500,9500,12000",
                         _append_text("9000,11000,10500,9500,120", "00"))

    def test_short_fragment_in_middle_appended(self):
        """短片段出现在中段不算重复（尾数就是被这条规则吃掉的）。"""
        self.assertEqual("abc中def 中", _append_text("abc中def", "中"))


if __name__ == "__main__":
    unittest.main()
