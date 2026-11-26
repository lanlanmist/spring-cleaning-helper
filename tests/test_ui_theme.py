# -*- coding: utf-8 -*-
"""主题键归一化（V4 S5.2）：纯数据规则，不需要 Qt 就能测。"""

import unittest

from ui import theme


class NormalizeTest(unittest.TestCase):
    def test_known_keys_pass_through(self):
        for key in ("taupe", "ink", "graphite", "green"):
            self.assertEqual(theme.normalize(key), key)

    def test_default_is_known_key(self):
        self.assertIn(theme.DEFAULT_THEME, theme.THEME_ORDER)

    def test_unknown_falls_back(self):
        for bad in ("light", "INK", "ink ", "", None, 3, 1.0, True, [], {}):
            self.assertEqual(theme.normalize(bad), theme.DEFAULT_THEME, repr(bad))

    def test_order_matches_tk_themes(self):
        """4 套主题是"平移"，键集合与顺序必须与 Tk 侧完全一致。"""
        from ui_widgets import THEME_ORDER as TK_ORDER

        self.assertEqual(tuple(theme.THEME_ORDER), tuple(TK_ORDER))

    def test_from_params(self):
        self.assertEqual(theme.from_params({"ui_theme": "green"}), "green")
        self.assertEqual(theme.from_params({}), theme.DEFAULT_THEME)
        self.assertEqual(theme.from_params({"ui_theme": None}), theme.DEFAULT_THEME)
        self.assertEqual(theme.from_params({"ui_theme": "nope"}), theme.DEFAULT_THEME)
        self.assertEqual(theme.from_params(None), theme.DEFAULT_THEME)
        self.assertEqual(theme.from_params([1, 2]), theme.DEFAULT_THEME)

    def test_index_of(self):
        self.assertEqual(theme.index_of("taupe"), 0)
        self.assertEqual(theme.index_of("green"), 3)
        self.assertEqual(theme.index_of("bogus"),
                         theme.THEME_ORDER.index(theme.DEFAULT_THEME))


if __name__ == "__main__":
    unittest.main()
