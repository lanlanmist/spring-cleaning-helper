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

    def test_five_keys_are_all_known(self):
        """5 套主题都要能通过归一化。S5.5b 删掉 Tk 后，不再有“Qt 独有键”这回事，
        所以这里直接锁键集。"""
        self.assertEqual(set(theme.THEME_ORDER),
                         {"light", "ink", "taupe", "graphite", "green"})
        for key in theme.THEME_ORDER:
            self.assertEqual(theme.normalize(key), key)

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
