# -*- coding: utf-8 -*-
"""OCR provider：两种引擎的返回结构归一，以及 core.ocr 的选引擎 / 缓存 / 失败缓存。

全部用假实现（假 impl、假 builder），不 import paddleocr 或 rapidocr，
毫秒级跑完——真模型加载三十秒，不能进单元测试。
"""

import os
import tempfile
import unittest
from unittest import mock

import numpy as np

import ocr_engine
from core import ocr as ocr_pool
from core.ocr import paddle_engine, rapid_engine
from core.ocr.base import text_lines

BOX = [[10, 20], [110, 20], [110, 48], [10, 48]]
FRAME = np.zeros((10, 20, 3), dtype=np.uint8)
MISSING_DIR = os.path.join(tempfile.gettempdir(), "no-such-ocr-model-dir")


class RapidNormalizeTest(unittest.TestCase):
    def test_three_tuple_becomes_pair(self):
        self.assertEqual(rapid_engine.normalize([[BOX, "A. 选项", 0.93]]),
                         [(BOX, ("A. 选项", 0.93))])

    def test_legacy_pair_shape(self):
        self.assertEqual(rapid_engine.normalize([[BOX, ("B", 0.8)]]),
                         [(BOX, ("B", 0.8))])

    def test_empty(self):
        self.assertEqual(rapid_engine.normalize(None), [])
        self.assertEqual(rapid_engine.normalize([]), [])


class RapidEngineTest(unittest.TestCase):
    def test_score_is_plain_float(self):
        engine = rapid_engine.RapidEngine(
            lambda _img: ([[BOX, "C", np.float32(0.5)]], 0.01))
        (box, (text, score)), = engine.ocr(FRAME)
        self.assertEqual(box, BOX)
        self.assertEqual(text, "C")
        self.assertIs(type(score), float)

    def test_upscale_restores_coordinates(self):
        seen = {}

        def fake(image):
            seen["shape"] = image.shape
            return ([[[[0, 0], [20, 0], [20, 10], [0, 10]], "D", 0.9]], 0.0)

        lines = rapid_engine.RapidEngine(fake, upscale=2).ocr(FRAME)
        self.assertEqual(seen["shape"], (20, 40, 3))       # 原图 10x20 放大一倍
        self.assertEqual(lines[0][0], [[0, 0], [10, 0], [10, 5], [0, 5]])

    def test_cls_argument_is_ignored(self):
        engine = rapid_engine.RapidEngine(lambda _img: ([], 0.0))
        self.assertEqual(engine.ocr(FRAME, cls=True), [])


class PaddleEngineTest(unittest.TestCase):
    class _Impl:
        def __init__(self, raw):
            self.raw = raw
            self.cls_seen = "未调用"

        def ocr(self, frame, cls=False):
            self.cls_seen = cls
            return self.raw

    def test_nested_result_flattened(self):
        impl = self._Impl([[[BOX, ("题干", 0.9)], [BOX, ("A", 0.8)]]])
        lines = paddle_engine.PaddleEngine(impl).ocr(FRAME, cls=False)
        self.assertEqual(text_lines(lines), [(BOX, "题干"), (BOX, "A")])
        self.assertFalse(impl.cls_seen)

    def test_empty_pages(self):
        for raw in ([], [None]):
            self.assertEqual(paddle_engine.PaddleEngine(self._Impl(raw)).ocr(FRAME), [])


class RapidBuildOptionsTest(unittest.TestCase):
    """ocr_engine_options -> RapidOCR 构造参数：前缀分发规则由包内决定，这里钉住映射。"""

    def test_default_only_touches_cls(self):
        self.assertEqual(rapid_engine.impl_kwargs({}), {"use_cls": False})
        self.assertEqual(rapid_engine.impl_kwargs(None), {"use_cls": False})

    def test_limit_side_len_maps_to_det_prefix(self):
        self.assertEqual(rapid_engine.impl_kwargs({"limit_side_len": 640}),
                         {"use_cls": False, "det_limit_side_len": 640})

    def test_zero_or_absent_limit_keeps_package_default(self):
        for value in (0, None, ""):
            self.assertEqual(rapid_engine.impl_kwargs({"limit_side_len": value}),
                             {"use_cls": False})

    def test_upscale_stays_out_of_impl_kwargs(self):
        # upscale 是适配器自己做的放大，不能漏给 RapidOCR
        self.assertEqual(rapid_engine.impl_kwargs({"upscale": 2}),
                         {"use_cls": False})


class ModelPathTest(unittest.TestCase):
    def test_missing_dir_falls_back(self):
        self.assertEqual(rapid_engine.model_paths(MISSING_DIR), {})
        self.assertEqual(paddle_engine.model_kwargs(MISSING_DIR), {})

    def test_rapid_needs_all_three_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, rapid_engine.MODEL_NAMES[0]), "wb").close()
            self.assertEqual(rapid_engine.model_paths(tmp), {})   # 缺两个就不算齐
            for name in rapid_engine.MODEL_NAMES[1:]:
                open(os.path.join(tmp, name), "wb").close()
            paths = rapid_engine.model_paths(tmp)
        self.assertEqual(set(paths), {"det_model_path", "rec_model_path",
                                      "cls_model_path"})


class EngineNameTest(unittest.TestCase):
    def test_default_and_unknown(self):
        # 3.4 起默认引擎是 rapid（paddle 只作可选回退）
        self.assertEqual(ocr_pool.DEFAULT_ENGINE, "rapid")
        self.assertEqual(ocr_pool.engine_name({}), "rapid")
        self.assertEqual(ocr_pool.engine_name({"ocr_engine": "nope"}), "rapid")
        self.assertEqual(ocr_pool.engine_name({"ocr_engine": "RAPID"}), "rapid")
        self.assertEqual(ocr_pool.engine_name({"ocr_engine": "paddle"}), "paddle")

    def test_options_only_dict(self):
        self.assertEqual(ocr_pool.engine_options(
            {"ocr_engine_options": {"use_cls": True}}), {"use_cls": True})
        self.assertEqual(ocr_pool.engine_options({"ocr_engine_options": "x"}), {})
        self.assertEqual(ocr_pool.engine_options({}), {})


class EnginePoolTest(unittest.TestCase):
    """get_engine 的缓存与失败缓存：换名字才重建，失败不反复重试。"""

    def setUp(self):
        ocr_pool.reset()
        self.built = []

    def tearDown(self):
        ocr_pool.reset()

    def _use_builder(self, behavior):
        def builder(name):
            def build(options):
                self.built.append((name, options))
                return behavior(name, options)
            return build
        patcher = mock.patch.object(ocr_pool, "_builder", builder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_same_engine_is_cached(self):
        self._use_builder(lambda name, options: name + "-engine")
        first = ocr_pool.get_engine({"ocr_engine": "paddle"})
        second = ocr_pool.get_engine({"ocr_engine": "paddle",
                                      "ocr_engine_options": {"use_cls": True}})
        self.assertIs(first, second)
        self.assertEqual(len(self.built), 1)

    def test_switching_rebuilds_with_its_own_options(self):
        self._use_builder(lambda name, options: name)
        self.assertEqual(ocr_pool.get_engine({"ocr_engine": "rapid",
                                              "ocr_engine_options": {"upscale": 2}}),
                         "rapid")
        self.assertEqual(self.built, [("rapid", {"upscale": 2})])
        self.assertEqual(ocr_pool.get_engine({"ocr_engine": "paddle"}), "paddle")
        self.assertEqual(len(self.built), 2)

    def test_failure_cached_without_retry(self):
        def explode(name, options):
            raise RuntimeError("模型没装")
        self._use_builder(explode)
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                ocr_pool.get_engine({"ocr_engine": "rapid"})
        self.assertEqual(len(self.built), 1)
        self.assertIsInstance(ocr_pool.error(), RuntimeError)
        self.assertFalse(ocr_pool.is_ready())
        self.assertFalse(ocr_pool.wait_ready(0))

    def test_reset_drops_instance(self):
        self._use_builder(lambda name, options: object())
        first = ocr_pool.get_engine({})
        ocr_pool.reset()
        self.assertFalse(ocr_pool.is_ready())
        self.assertIsNot(first, ocr_pool.get_engine({}))
        self.assertEqual(len(self.built), 2)

    def test_warm_up_reports_success(self):
        self._use_builder(lambda name, options: object())
        ok, seconds, err = ocr_pool.warm_up()
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertGreaterEqual(seconds, 0)
        self.assertTrue(ocr_pool.wait_ready(0))


class TextLinesTest(unittest.TestCase):
    def test_drops_scores(self):
        self.assertEqual(text_lines([(BOX, ("A", 0.5))]), [(BOX, "A")])
        self.assertEqual(text_lines([]), [])
        self.assertEqual(text_lines(None), [])


class ThinShellTest(unittest.TestCase):
    """ocr_engine.py 只是转发：旧函数名还在，语义跟着 core.ocr。"""

    def tearDown(self):
        ocr_pool.reset()

    def test_get_ocr_forwards(self):
        sentinel = object()
        with mock.patch.object(ocr_pool, "_builder",
                               lambda name: (lambda options: sentinel)):
            self.assertIs(ocr_engine.get_ocr(), sentinel)
        self.assertTrue(ocr_engine.is_ocr_ready())
        self.assertIsNone(ocr_engine.ocr_error())
        self.assertTrue(ocr_engine.wait_ocr_ready(0))


if __name__ == "__main__":
    unittest.main()
