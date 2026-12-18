# -*- coding: utf-8 -*-
"""区域识别与帧级 OCR 缓存：都是"少跑一次就少付两秒"的机械活儿。

不读图、不加载模型：引擎是假的，只记录被调用了几次。
S4.2 起缓存在 `core.vision.Vision` 里；Tk 时代的 `VisionMixin` 已随 S5.5b 删除。
"""

import unittest
from unittest import mock

import numpy as np

import core.vision as vision_module
from core.ocr import roi
from core.vision import FRAME_CACHE_SIZE, Vision

FRAME = np.zeros((200, 100, 3), dtype=np.uint8)
BOX = [[0, 0], [10, 0], [10, 10], [0, 10]]


def line(x0, y0, x1, y1, text):
    return ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], text)


class CropTest(unittest.TestCase):

    def test_offset_is_top_left(self):
        region, offset = roi.crop(FRAME, (10, 20, 50, 80))
        self.assertEqual((60, 40, 3), region.shape, "框高 60、宽 40")
        self.assertEqual((10, 20), offset)

    def test_out_of_range_is_clamped(self):
        region, offset = roi.crop(FRAME, (-30, -5, 500, 900))
        self.assertEqual(FRAME.shape, region.shape)
        self.assertEqual((0, 0), offset)

    def test_degenerate_box_gives_nothing(self):
        self.assertEqual((None, None), roi.crop(FRAME, (50, 50, 51, 51)),
                         "一两像素的框没有识别价值，不如直接返回空")
        self.assertEqual((None, None), roi.crop(FRAME, None))
        self.assertEqual((None, None), roi.crop(None, (0, 0, 10, 10)))


class ShiftLinesTest(unittest.TestCase):

    def test_shift_moves_every_corner(self):
        got = roi.shift_lines([line(0, 0, 10, 10, "A")], 5, 7)
        self.assertEqual([[5, 7], [15, 7], [15, 17], [5, 17]], got[0][0])
        self.assertEqual("A", got[0][1])

    def test_zero_offset_keeps_content(self):
        got = roi.shift_lines([line(0, 0, 10, 10, "A")], 0, 0)
        self.assertEqual([[0, 0], [10, 0], [10, 10], [0, 10]], got[0][0])

    def test_empty_passthrough(self):
        self.assertEqual([], roi.shift_lines(None, 5, 5))
        self.assertEqual([], roi.shift_lines([], 5, 5))


class OcrRegionTest(unittest.TestCase):

    def test_engine_sees_crop_and_result_is_shifted_back(self):
        seen = []

        class Engine:
            def ocr(self, frame, cls=False):
                seen.append(frame.shape)
                return [([[0, 0], [4, 0], [4, 4], [0, 4]], ("A.", 0.9))]

        got = roi.ocr_region(Engine(), FRAME, (10, 20, 50, 80))
        self.assertEqual([(60, 40, 3)], seen)
        self.assertEqual([[10, 20], [14, 20], [14, 24], [10, 24]], got[0][0])
        self.assertEqual("A.", got[0][1])

    def test_cls_flag_reaches_engine(self):
        seen = []

        class Engine:
            def ocr(self, frame, cls=False):
                seen.append(cls)
                return []

        roi.ocr_region(Engine(), FRAME, (0, 0, 20, 20), cls=True)
        self.assertEqual([True], seen)

    def test_empty_box_never_calls_engine(self):
        class Engine:
            def ocr(self, frame, cls=False):
                raise AssertionError("空框不该惊动引擎")

        self.assertEqual([], roi.ocr_region(Engine(), FRAME, (0, 0, 1, 1)))


class CountEngine:
    """每次调用换一个文本，便于看出结果到底来自哪一次推理。"""

    def __init__(self):
        self.calls = 0

    def ocr(self, frame, cls=False):
        self.calls += 1
        return [(BOX, (f"第{self.calls}次", 0.9))]


class FrameCacheTest(unittest.TestCase):

    def setUp(self):
        self.engine = CountEngine()
        patcher = mock.patch.object(vision_module, "get_ocr",
                                    lambda: self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)
        cleaner = mock.patch.object(vision_module, "remove_watermark",
                                    lambda frame: frame)
        cleaner.start()
        self.addCleanup(cleaner.stop)
        self.view = Vision()

    def test_same_frame_recognised_once(self):
        first = self.view.ocr_frame(FRAME)
        second = self.view.ocr_frame(FRAME.copy())
        self.assertEqual(1, self.engine.calls)
        self.assertIs(first, second)

    def test_changed_frame_is_recognised_again(self):
        self.view.ocr_frame(FRAME)
        changed = FRAME.copy()
        changed[0, 0, 0] = 1
        self.view.ocr_frame(changed)
        self.assertEqual(2, self.engine.calls)

    def test_band_regions_do_not_evict_full_frame(self):
        """竖带/标签行是局部识别，不能把全屏那份挤出去。"""
        self.view.ocr_frame(FRAME)
        for width in (20, 30, 40):
            self.view.ocr_frame(FRAME[:, :width])
        self.view.ocr_frame(FRAME)
        self.assertEqual(4, self.engine.calls, "全屏命中，三次局部各算一次")

    def test_cache_is_bounded(self):
        frames = []
        for value in range(FRAME_CACHE_SIZE + 1):
            frame = FRAME.copy()
            frame[0, 0, 0] = value + 1
            frames.append(frame)
            self.view.ocr_frame(frame)
        self.assertEqual(FRAME_CACHE_SIZE, len(self.view._cache))
        # 最早那帧已被淘汰，再识别要重新跑
        self.view.ocr_frame(frames[0])
        self.assertEqual(FRAME_CACHE_SIZE + 2, self.engine.calls)

    def test_empty_result_also_cached(self):
        """识别失败也算一次结果（None），别让失败帧每轮重跑。"""

        class Silent:
            def __init__(self):
                self.calls = 0

            def ocr(self, frame, cls=False):
                self.calls += 1
                return []

        silent = Silent()
        with mock.patch.object(vision_module, "get_ocr", lambda: silent):
            self.assertIsNone(self.view.ocr_frame(FRAME))
            self.assertIsNone(self.view.ocr_frame(FRAME))
        self.assertEqual(1, silent.calls)


class OcrRegionViaViewTest(unittest.TestCase):

    def test_region_result_uses_full_frame_coordinates(self):
        class Engine:
            def ocr(self, frame, cls=False):
                return [(BOX, ("A.", 0.9))]

        with mock.patch.object(vision_module, "get_ocr", lambda: Engine()), \
                mock.patch.object(vision_module, "remove_watermark",
                                  lambda frame: frame):
            view = Vision()
            got = view.ocr_region(FRAME, (10, 20, 50, 80))
        self.assertEqual([[10, 20], [20, 20], [20, 30], [10, 30]], got[0][0])


if __name__ == "__main__":
    unittest.main()
