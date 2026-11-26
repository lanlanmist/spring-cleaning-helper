# -*- coding: utf-8 -*-
"""窗口几何记忆（V4 S5.1）：纯数据规则，不需要显示环境。

真机一次跑出来的数字：首启居中 → 关窗写 (370, 116, 1180, 800) → 二次
启动回到同一处。这里把其中「会出错的部分」拆开测：尺寸过小/过大、坐标
被手改成字符串、上次记的位置已不在当前屏幕上（换显示器、拔掉扩展屏）。
"""

import json
import os
import tempfile
import unittest

from ui import settings

SCREEN = (0, 0, 1920, 1040)          # 1920x1080 扣掉任务栏的可用区域


class RestoreTest(unittest.TestCase):
    def test_missing_uses_defaults_and_centers(self):
        """第一次启动：没有 ui_window，用默认尺寸、位置交给系统。"""
        self.assertEqual(settings.restore(None, SCREEN),
                         (settings.DEFAULT_W, settings.DEFAULT_H, None, None))
        self.assertEqual(settings.restore({}, SCREEN),
                         (settings.DEFAULT_W, settings.DEFAULT_H, None, None))

    def test_saved_geometry_kept(self):
        raw = {"x": 370, "y": 116, "w": 1180, "h": 800}
        self.assertEqual(settings.restore(raw, SCREEN), (1180, 800, 370, 116))

    def test_too_small_falls_back_to_default(self):
        """手改成 300x200 这种尺寸会让布局挤爆，回默认而不是硬用。"""
        raw = {"x": 10, "y": 10, "w": 300, "h": 200}
        self.assertEqual(settings.restore(raw, SCREEN),
                         (settings.DEFAULT_W, settings.DEFAULT_H, 10, 10))

    def test_oversize_clamped_to_screen(self):
        """记的是 4K 上的尺寸，现在换到 1920 屏：夹到屏幕，别把标题栏推出去。"""
        raw = {"x": 0, "y": 0, "w": 3840, "h": 2160}
        self.assertEqual(settings.restore(raw, SCREEN), (1920, 1040, 0, 0))

    def test_offscreen_position_centers(self):
        """上次在右下角副屏，副屏拔了：位置不可达 → 回中。"""
        raw = {"x": 2600, "y": 1500, "w": 1180, "h": 800}
        self.assertEqual(settings.restore(raw, SCREEN),
                         (1180, 800, None, None))
        raw = {"x": -5000, "y": 0, "w": 1180, "h": 800}
        self.assertEqual(settings.restore(raw, SCREEN),
                         (1180, 800, None, None))

    def test_partly_offscreen_kept(self):
        """只露出一点标题栏也算可达：用户能抓到就能拖回来。"""
        raw = {"x": 1900, "y": 100, "w": 1180, "h": 800}
        self.assertEqual(settings.restore(raw, SCREEN), (1180, 800, 1900, 100))

    def test_bad_types_tolerated(self):
        """参数被手改成字符串/浮点也要读得懂，垃圾值按缺失处理。"""
        raw = {"x": "100", "y": 100.0, "w": "1200", "h": None}
        self.assertEqual(settings.restore(raw, SCREEN),
                         (1200, settings.DEFAULT_H, 100, 100))
        raw = {"x": "左边", "y": True, "w": [], "h": {"a": 1}}
        self.assertEqual(settings.restore(raw, SCREEN),
                         (settings.DEFAULT_W, settings.DEFAULT_H, None, None))

    def test_negative_screen_tolerated(self):
        """副屏在主屏左边时可用区域 x 为负，不该被当成非法值。"""
        screen = (-1920, 0, 1920, 1040)
        raw = {"x": -1800, "y": 100, "w": 1180, "h": 800}
        self.assertEqual(settings.restore(raw, screen), (1180, 800, -1800, 100))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "params.json")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"prompt": "只回字母", "window_topmost": True}, f,
                      ensure_ascii=False)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def test_store_coerces_to_int(self):
        self.assertEqual(settings.store(1.7, 2.2, 1180.0, 800.4),
                         {"x": 1, "y": 2, "w": 1180, "h": 800})

    def test_save_only_touches_ui_window(self):
        """只更新 ui_window：prompt / window_topmost 这些别的键必须原样在。"""
        self.assertIsNone(settings.save_window_state(
            self.path, settings.store(370, 116, 1180, 800)))
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["ui_window"],
                         {"x": 370, "y": 116, "w": 1180, "h": 800})
        self.assertEqual(data["prompt"], "只回字母")
        self.assertTrue(data["window_topmost"])
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_save_then_load_roundtrip(self):
        settings.save_window_state(self.path, settings.store(370, 116, 1180, 800))
        self.assertEqual(settings.load_window_state(self.path, SCREEN),
                         (1180, 800, 370, 116))

    def test_load_missing_file_uses_defaults(self):
        self.assertEqual(
            settings.load_window_state(os.path.join(self.dir, "none.json"), SCREEN),
            (settings.DEFAULT_W, settings.DEFAULT_H, None, None))

    def test_save_failure_returns_error(self):
        """写不进去（目录不存在）只回报错误，不能把关窗流程炸掉。"""
        bad = os.path.join(self.dir, "no_such_dir", "params.json")
        self.assertIsNotNone(settings.save_window_state(bad, settings.store(1, 2, 3, 4)))

    def test_broken_json_treated_as_empty(self):
        """params.json 被写坏时不能抛：回默认，也别把坏文件的内容写回去。"""
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{ 半截")
        self.assertEqual(settings.read_params(self.path), {})
        settings.save_window_state(self.path, settings.store(1, 2, 3, 4))
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"ui_window": {"x": 1, "y": 2, "w": 3, "h": 4}})


if __name__ == "__main__":
    unittest.main()
