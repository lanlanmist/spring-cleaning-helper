# -*- coding: utf-8 -*-
"""叠加层绘制：几何落点与"不改原图"两个基本约定。

不比对整张图的像素（字体渲染各机器可能不同），只断言每种元素确实被画到了
预期区域、点击点落在十字中心、以及函数不产生副作用。
"""

import os
import tempfile
import unittest

from PIL import Image

from core.overlay import (COLOR_BAND, COLOR_CLICK, COLOR_OCR, COLOR_SLOT,
                          render_overlay, save_overlay)

W, H = 300, 400
WHITE = (255, 255, 255)

DEBUG = {
    "ocr_boxes": [[[10, 20], [90, 20], [90, 40], [10, 40]],
                  [[10, 60], [80, 60], [80, 78], [10, 78]]],
    "band": (0, 0, 60, H),
    "slots": [("A", 100), ("B", 160)],
    "click": (150, 200),
    "state": "question",
}


def blank():
    return Image.new("RGB", (W, H), WHITE)


def count_color(img, color):
    """统计图中等于 color 的像素数（用于判断某元素是否被画出来）。"""
    return sum(1 for px in img.getdata() if px == color)


class RenderOverlayTest(unittest.TestCase):

    def test_size_and_mode_preserved(self):
        out = render_overlay(blank(), DEBUG)
        self.assertEqual((W, H), out.size)
        self.assertEqual("RGB", out.mode)

    def test_each_element_drawn(self):
        out = render_overlay(blank(), DEBUG)
        self.assertGreater(count_color(out, COLOR_OCR), 0, "OCR 框未画出")
        self.assertGreater(count_color(out, COLOR_BAND), 0, "选项竖带未画出")
        self.assertGreater(count_color(out, COLOR_SLOT), 0, "槽位线未画出")
        self.assertGreater(count_color(out, COLOR_CLICK), 0, "点击点未画出")

    def test_click_marker_centered(self):
        out = render_overlay(blank(), DEBUG)
        self.assertEqual(COLOR_CLICK, out.getpixel((150, 200)))

    def test_slot_hits_expected_row(self):
        """槽位横线应落在给定 y 上，且不出竖带右边界。"""
        out = render_overlay(blank(), DEBUG)
        self.assertEqual(COLOR_SLOT, out.getpixel((30, 100)))
        self.assertNotEqual(COLOR_SLOT, out.getpixel((120, 100)))
        self.assertNotEqual(COLOR_SLOT, out.getpixel((30, 130)))

    def test_original_image_untouched(self):
        src = blank()
        render_overlay(src, DEBUG)
        self.assertEqual(0, count_color(src, COLOR_OCR))
        self.assertEqual(W * H, count_color(src, WHITE))

    def test_empty_debug_is_identity(self):
        src = blank()
        out = render_overlay(src, {})
        self.assertEqual(0, sum(1 for a, b in zip(src.getdata(), out.getdata())
                                if a != b))

    def test_partial_debug_tolerated(self):
        """缺字段（只给点击点）不应抛异常。"""
        out = render_overlay(blank(), {"click": (10, 10)})
        self.assertGreater(count_color(out, COLOR_CLICK), 0)

    def test_scale_changes_nothing_structurally(self):
        out = render_overlay(blank(), DEBUG, scale=0.5)
        self.assertEqual((W, H), out.size)
        self.assertGreater(count_color(out, COLOR_OCR), 0)

    def test_save_overlay_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "overlay.png")
            save_overlay(blank(), DEBUG, path)
            self.assertTrue(os.path.isfile(path))
            with Image.open(path) as im:
                self.assertEqual((W, H), im.size)


if __name__ == "__main__":
    unittest.main()
