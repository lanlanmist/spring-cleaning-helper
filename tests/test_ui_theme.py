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

    def test_tk_prefix_matches_tk_themes(self):
        """前 4 套是 Tk 的"平移"，键名与顺序必须与 Tk 侧一致；
        `light` 是 Qt 侧独有项，追加在末尾且不得与 Tk 键撞名。"""
        from ui_widgets import THEME_ORDER as TK_ORDER

        self.assertEqual(theme.tk_keys(), tuple(TK_ORDER))
        self.assertEqual(tuple(theme.THEME_ORDER[:4]), tuple(TK_ORDER))
        self.assertEqual(set(TK_ORDER) & set(theme.THEME_ORDER[4:]), set())
        self.assertEqual(len(theme.THEME_ORDER), 5)

    def test_light_key_is_qt_only(self):
        """light 必须合法（Qt 能切），但 Tk 侧只有 4 套——Tk 遇未知键静默回落，不会崩。"""
        from ui_widgets import THEMES as TK_THEMES

        self.assertEqual(theme.normalize("light"), "light")
        self.assertNotIn("light", TK_THEMES)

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
        self.assertEqual(theme.index_of("light"), 4)
        self.assertEqual(theme.index_of("bogus"),
                         theme.THEME_ORDER.index(theme.DEFAULT_THEME))


if __name__ == "__main__":
    unittest.main()
