# -*- coding: utf-8 -*-
"""插屏关闭键 `core/popup.py`（S22.1）：合成图，全部离线。

判据是“暗遮罩上的白色细圆环”，所以这里也照着这个结构造图：
- 暗底 + 白环 + 白 ×  → 应命中圆心；
- 同一个圆环画在**亮底**上 → 不命中（聊天页、键盘、白卡片上的图标）；
- 暗底上一条白横线（海报上「下次不再提示」那行字）→ 不命中
  （白点占比够了，但绕不了一圈）。

真机四张截图另用 `_build/_essay_live/popup_check.py` 验（广告命中真关闭键、
首页/聊天页/任务列表都不命中）。
"""

import unittest

import numpy as np

from core import popup


def blank(height=800, width=360, level=100):
    """暗遮罩底色（真机实测灰阶 ≈100）。"""
    return np.full((height, width, 3), level, dtype="uint8")


def draw_ring(frame, cx, cy, radius, level=255, thickness=3):
    """画一个白色细圆环（线宽 3px，和真机一样）。"""
    height, width = frame.shape[:2]
    yy, xx = np.mgrid[0:height, 0:width]
    distance = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    ring = np.abs(distance - radius) <= thickness / 2.0
    frame[ring] = level


def draw_cross(frame, cx, cy, arm=10, level=255):
    """画白色 ×：两笔画在圆心交会。"""
    for step in range(-arm, arm + 1):
        for dx, dy in ((step, step), (step, -step)):
            x, y = cx + dx, cy + dy
            if 0 <= y < frame.shape[0] and 0 <= x < frame.shape[1]:
                frame[y, x] = level
                frame[y, max(0, x - 1)] = level


class FindCloseButtonTest(unittest.TestCase):
    def radius(self, frame):
        return max(6, int(round(frame.shape[0] * popup.RING_RATIO)))

    def test_ring_on_dark_mask_is_found(self):
        frame = blank()
        cx, cy = 180, 650
        draw_ring(frame, cx, cy, self.radius(frame))
        draw_cross(frame, cx, cy)
        spot = popup.find_close_button(frame)
        self.assertIsNotNone(spot, "暗遮罩上的白色细圆环应当认出来")
        self.assertLessEqual(abs(spot[0] - cx), 8)
        self.assertLessEqual(abs(spot[1] - cy), 8)

    def test_ring_on_bright_page_is_not_found(self):
        """亮底上的同款图标不是插屏：聊天页的剪刀、键盘键帽都是这种。"""
        frame = blank(level=250)
        draw_ring(frame, 180, 650, self.radius(frame), level=110)
        draw_cross(frame, 180, 650, level=110)
        self.assertIsNone(popup.find_close_button(frame))

    def test_bright_line_on_mask_is_not_found(self):
        """海报上「下次不再提示」那行白字：白点占比够，但绕不成一圈。"""
        frame = blank()
        frame[640:652, 20:340] = 255
        self.assertIsNone(popup.find_close_button(frame))

    def test_ring_too_high_on_screen_is_ignored(self):
        """搜索区从 0.50H 起：屏幕上半截的圆环不在候选范围内。"""
        frame = blank()
        cx, cy = 180, int(800 * 0.30)
        draw_ring(frame, cx, cy, self.radius(frame))
        draw_cross(frame, cx, cy)
        self.assertIsNone(popup.find_close_button(frame))

    def test_ring_of_any_size_is_found(self):
        """环的大小跟屏幕密度走，不是一个定值。

        真机取证（2026-12-10）：HONOR V20（1080x2310，密度 480）半径 38px；
        REDMI K80（1440x3200，密度 600）半径 52px——都是 0.0163H，但钉死比例的
        版本在 K80 上整段没认出来（`logs/run_20261210_101913.log`）。所以半径
        改成从图上量，这里用一圈大小不同的合成图验它量得准不准。
        """
        for ratio in (0.011, 0.014, popup.RING_RATIO, 0.019, 0.022):
            frame = blank()
            radius = max(6, int(round(frame.shape[0] * ratio)))
            cx, cy = 180, 650
            draw_ring(frame, cx, cy, radius)
            draw_cross(frame, cx, cy, arm=max(3, radius // 2))
            spot = popup.find_close_button(frame)
            self.assertIsNotNone(spot, "半径 %.4fH 也该认出来" % ratio)
            self.assertLessEqual(abs(spot[0] - cx), 8)
            self.assertLessEqual(abs(spot[1] - cy), 8)

    def test_empty_and_odd_frames(self):
        self.assertIsNone(popup.find_close_button(None))
        self.assertIsNone(popup.find_close_button("不是图"))
        self.assertIsNone(popup.find_close_button(np.zeros((10, 10, 3),
                                                           dtype="uint8")))


if __name__ == "__main__":
    unittest.main()
