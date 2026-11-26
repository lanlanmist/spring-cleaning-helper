# -*- coding: utf-8 -*-
"""主题键归一化（V4 S5.2）：纯数据规则，不需要 Qt 就能测。"""

import unittest

from ui import theme


class NormalizeTest(unittest.TestCase):
    def test_known_keys_pass_through(self):
        for key in theme.THEME_ORDER:
            self.assertEqual(theme.normalize(key), key)

    def test_default_is_known_key(self):
        self.assertIn(theme.DEFAULT_THEME, theme.THEME_ORDER)

    def test_unknown_falls_back(self):
        for bad in ("dark", "INK", "ink ", "", None, 3, 1.0, True, [], {}):
            self.assertEqual(theme.normalize(bad), theme.DEFAULT_THEME, repr(bad))

    def test_default_is_light(self):
        """开箱浅色（S5.2c）：默认主题必须是 light，且在色点第一位。"""
        self.assertEqual(theme.DEFAULT_THEME, "light")
        self.assertEqual(theme.THEME_ORDER[0], "light")
        self.assertEqual(theme.index_of(theme.DEFAULT_THEME), 0)

    def test_order_is_light_ink_then_rest(self):
        """色点顺序：浅色第一、深色（ink）第二，其余三套跟在后面。"""
        self.assertEqual(theme.THEME_ORDER[:2], ("light", "ink"))
        self.assertEqual(set(theme.THEME_ORDER[2:]),
                         {"taupe", "graphite", "green"})
        self.assertEqual(len(theme.THEME_ORDER), 5)

    def test_key_sets_relate_to_tk(self):
        """Tk 那 4 个键都必须在；`light` 是 Qt 独有项。两边**不要求顺序一致**，
        因为展示顺序已按"浅色优先"排过，与 Tk 的 THEME_ORDER 无关。"""
        from ui_widgets import THEME_ORDER as TK_ORDER

        self.assertEqual(theme.tk_keys(), tuple(TK_ORDER))
        self.assertEqual(set(TK_ORDER) - set(theme.THEME_ORDER), set())
        self.assertEqual(set(theme.THEME_ORDER) - set(TK_ORDER), {"light"})

    def test_light_key_is_qt_only(self):
        """light 必须合法（Qt 能切），但 Tk 侧只有 4 套——Tk 遇未知键静默回落，不会崩。"""
        from ui_widgets import THEMES as TK_THEMES

        self.assertEqual(theme.normalize("light"), "light")
        self.assertNotIn("light", TK_THEMES)

    def test_tk_falls_back_on_light(self):
        """Tk 取色的那一半：apply_theme("light") 必须静默回落 taupe。

        落盘的"请求键"由 ocr_app._ui_theme_param 负责（此处不断言），锁住回退
        这一半是为了提醒：Tk 永远拿不到 light 的色值，这是设计而不是 bug。
        """
        from ui_widgets import DEFAULT_THEME as TK_DEFAULT, apply_theme

        self.assertEqual(apply_theme("light"), TK_DEFAULT)
        apply_theme("taupe")            # 复位全局，别影响后面的用例

    def test_from_params(self):
        self.assertEqual(theme.from_params({"ui_theme": "green"}), "green")
        self.assertEqual(theme.from_params({}), theme.DEFAULT_THEME)
        self.assertEqual(theme.from_params({"ui_theme": None}), theme.DEFAULT_THEME)
        self.assertEqual(theme.from_params({"ui_theme": "nope"}), theme.DEFAULT_THEME)
        self.assertEqual(theme.from_params(None), theme.DEFAULT_THEME)
        self.assertEqual(theme.from_params([1, 2]), theme.DEFAULT_THEME)

    def test_index_of(self):
        self.assertEqual(theme.index_of("light"), 0)
        self.assertEqual(theme.index_of("ink"), 1)
        self.assertEqual(theme.index_of("taupe"), 2)
        self.assertEqual(theme.index_of("green"), 4)
        self.assertEqual(theme.index_of("bogus"),
                         theme.THEME_ORDER.index(theme.DEFAULT_THEME))


if __name__ == "__main__":
    unittest.main()
