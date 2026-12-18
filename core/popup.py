# -*- coding: utf-8 -*-
"""插屏浮层的关闭键（V4 S22.1）：暗遮罩上的白色细圆环 + 白色 ×。

「数智江南」冷启动会先盖一张培训海报：半透明黑遮罩蒙住首页，关闭键是
遮罩上的**白色细圆环 + 白色 ×**，圆心在屏幕正中偏下。这东西不响应返回键，
又把首页特征词挡住，`core.spine.Spine.go_home` 会一路按返回，直到退到桌面。

真机剖面（2026-12-10，两台机器各取一张广告帧）：

    HONOR V20 1080x2310 密度 480：圆心 (539, 1894) = (0.499W, 0.820H)，环 r ≈ 38px
    REDMI K80 1440x3200 密度 600：圆心 (719, 2556) = (0.499W, 0.799H)，环 r ≈ 52px

    r ≈  0~0.4R   亮度 ~101  白 20~40%   ← 白 × 的笔画
    r ≈     R     亮度 ~200  白 60~97%   ← 白色细环（线宽 2~3px）
    r ≈ 1.35R 以外 亮度 ~100  白  0%     ← 遮罩

**半径是从图上量出来的，不是查表**。两台机器的环分别是 38px 与 52px，都是
0.0163H——但这是因为密度换算恰好一致；一旦换成别的屏幕或系统字号，比例就会
漂。此前把比例钉死成 0.0139H，在 K80 上整段没认出来（`logs/run_20261210_101913.log`
里一条“认出浮层”都没有）：钉死比例的版本只能靠采样带把环“兜”进去，圆心一
偏 5px 覆盖率就掉到 0.62，判据翻面。所以现在只拿比例当“期望尺寸”定窗口大小，
真正的半径由径向白占比曲线的峰值给出（见 `_measure_ring`）。

**“环外必须暗”是这条判据的立身之本**：聊天页输入框、软键盘键帽、白卡片上
的图标也都是“中间有白、圆环位置有白”，但它们的环外是亮的——只有插屏浮层
会把四周压暗。少了这一条，答题页的剪刀图标就能骗过检测。

识别不到（没广告、截图失败）一律返回 None，调用方照走原流程，不抛异常。
"""

import numpy as np

# 搜索区域（占屏比）：关闭键在中间靠下。聊天页底部有输入区，所以不能
# 放宽到整屏——那一带的亮图标会白白耗掉每帧的检查时间。
SEARCH_X = (0.20, 0.80)
SEARCH_Y = (0.50, 0.98)

# 环半径的**期望值**占屏高（两台真机都是 0.0163H）。只用来定窗口大小和
# 半径搜索区间，识别时以曲线峰值为准。
RING_RATIO = 0.0163
RING_SPAN = (0.55, 1.55)   # 半径在期望值的这个倍数区间里扫（步长 2px）
WHITE = 190                # 灰阶过这个值算白（细环有抗锯齿，别卡到 230）
DARK = 165                 # 灰阶低于这个算“被遮罩压暗”

CENTER_DARK = 0.25         # 圆心那块里遮罩灰的占比下限（× 是白的，盘底是灰的）
SPOT_WHITE = (0.03, 0.45)  # 候选窗口里的白占比：太低是整片遮罩，太高是白底
CENTER_WHITE = (0.03, 0.60)  # 圆心一圈里的白占比（× 的笔画）：上限挡住实心白盘
RING_PEAK = 0.45           # 峰值半径上一圈里擦到白的角度占比下限
RING_COVER = 0.75          # 同一圈上“整圈都在”的角度占比（峰值半径处应接近 1）
OUTER_WHITE = 0.10         # 环外白占比上限
OUTER_MEAN = 175           # 环外平均亮度上限

ANGLES = 24


def _gray(frame):
    """RGB → 灰阶（int32：`r*299` 会溢出 int16，别省这一步）。"""
    r = frame[:, :, 0].astype(np.int32)
    g = frame[:, :, 1].astype(np.int32)
    b = frame[:, :, 2].astype(np.int32)
    return (r * 299 + g * 587 + b * 114) // 1000


def _integral(mask):
    """布尔掩码的积分图，用来 O(1) 算窗口内的白点占比。"""
    ii = np.zeros((mask.shape[0] + 1, mask.shape[1] + 1), np.int32)
    ii[1:, 1:] = mask.astype(np.int32).cumsum(0).cumsum(1)
    return ii


def _box_ratio(ii, size):
    """每个 `size×size` 窗口里的均值（结果比原图小 `size-1`）。"""
    area = float(size * size)
    return (ii[size:, size:] - ii[:-size, size:]
            - ii[size:, :-size] + ii[:-size, :-size]) / area


def _samples(gray, cx, cy, r0, r1, count=20, steps=3):
    """以 (cx, cy) 为中心、半径 `r0~r1` 上取 `count×steps` 个灰阶，越界钳住。"""
    angle = np.linspace(0, 2 * np.pi, count, endpoint=False)
    xs = []
    ys = []
    for radius in np.linspace(r0, r1, steps):
        xs.extend((cx + radius * np.cos(angle)).astype(int))
        ys.extend((cy + radius * np.sin(angle)).astype(int))
    xs = np.clip(np.array(xs), 0, gray.shape[1] - 1)
    ys = np.clip(np.array(ys), 0, gray.shape[0] - 1)
    return gray[ys, xs]


_ANGLE = np.linspace(0, 2 * np.pi, ANGLES, endpoint=False)
_COS = np.cos(_ANGLE)
_SIN = np.sin(_ANGLE)


def _sample_rings(gray, cx, cy, radii):
    """每个候选按各自的半径批量取点：`radii` 为 (候选, 圈数) → 结果 (候选, 圈数, 角度)。

    一整屏有上百个候选、每个候选要扫二十几个半径，逐点取会把每帧的检查时间
    拖到几百毫秒；一次算完剩下的就是几次 `mean`。
    """
    xs = cx[:, None, None] + radii[:, :, None] * _COS[None, None, :]
    ys = cy[:, None, None] + radii[:, :, None] * _SIN[None, None, :]
    xs = np.clip(xs.astype(np.int32), 0, gray.shape[1] - 1)
    ys = np.clip(ys.astype(np.int32), 0, gray.shape[0] - 1)
    return gray[ys, xs]


def _measure_ring(gray, cx, cy, radii):
    """沿径向扫一圈，返回每个候选的 (峰值半径, 该处白占比, 该处整圈覆盖)。

    半径不是常量（见模块说明），所以这里让它从图里冒出来：白占比曲线在环所在
    的半径上会出现一个尖峰，取值最大的那个半径才是这个按钮的真实大小。
    """
    white = _sample_rings(gray, cx, cy,
                          np.repeat(radii[None, :], len(cx), axis=0)) >= WHITE
    fraction = white.mean(axis=2)
    peak = fraction.argmax(axis=1)
    rows = np.arange(len(cx))
    return radii[peak], fraction[rows, peak], white[rows, peak].mean(axis=1)


def _mask_around(gray, cx, cy, ring_r):
    """环里环外的亮度形状对不对：圆心那块有遮罩灰、环外被压暗。"""
    inner = _sample_rings(gray, cx, cy,
                          np.multiply.outer(ring_r, np.linspace(0.0, 0.55, 3)))
    outer = _sample_rings(gray, cx, cy,
                          np.multiply.outer(ring_r, np.linspace(1.35, 1.75, 3)))
    inner_white = (inner >= WHITE).mean(axis=(1, 2))
    low, high = CENTER_WHITE
    return (((inner < DARK).mean(axis=(1, 2)) >= CENTER_DARK)
            & (inner_white >= low) & (inner_white <= high)
            & ((outer >= WHITE).mean(axis=(1, 2)) <= OUTER_WHITE)
            & (outer.mean(axis=(1, 2)) <= OUTER_MEAN))


def _thin(spots, cell):
    """相邻候选合成一个：同一个小按钮会摊出几十个候选，精修后是同一个圆心。"""
    seen = set()
    kept = []
    for spot in spots:
        key = (spot[0] // cell, spot[1] // cell)
        if key in seen:
            continue
        seen.add(key)
        kept.append(spot)
    return kept


def _refine(gray, cx, cy, radius):
    """用白点质心把圆心挪正。

    网格抽样只能保证“落在附近”：差几个像素，径向曲线的峰值就会糊成一片
    （真机实测圆心偏 2px，整圈覆盖率就从 1.00 掉到 0.75，正好压在门槛上）。
    圆环和 × 都关于圆心对称，所以窗口里白点的质心就是圆心。窗口要比环宽一圈
    （2.2R）——1.6R 装不下稍微大一号的环，质心会被截掉的那半边带偏；迭代两遍
    是因为第一遍挪过去之后，窗口才是正对着环的。
    """
    span = int(radius * 2.2)
    for _ in range(2):
        x0 = max(0, cx - span)
        x1 = min(gray.shape[1], cx + span + 1)
        y0 = max(0, cy - span)
        y1 = min(gray.shape[0], cy + span + 1)
        ys, xs = np.nonzero(gray[y0:y1, x0:x1] >= WHITE)
        if len(xs) < 10:
            return cx, cy
        spot = (int(round(x0 + xs.mean())), int(round(y0 + ys.mean())))
        if abs(spot[0] - cx) > radius or abs(spot[1] - cy) > radius:
            return cx, cy          # 旁边有别的东西在拉质心，别跟着跑
        if spot == (cx, cy):
            return spot
        cx, cy = spot
    return cx, cy


def find_close_button(frame):
    """在这一帧里找插屏的关闭键；找到返回圆心 `(x, y)`，没有返回 None。

    先按“圆心那块有白”筛掉整片遮罩（占比 0）与白背景（占比过高），再用白点
    质心把圆心挪正，最后在量出来的半径上校验环与遮罩。整屏只走一次积分图，
    半径扫一遍是批量取点，普通帧几十毫秒。
    """
    if frame is None or getattr(frame, "ndim", 0) != 3:
        return None
    height, width = frame.shape[:2]
    if height < 200 or width < 100:
        return None
    expected = height * RING_RATIO
    x0, x1 = int(width * SEARCH_X[0]), int(width * SEARCH_X[1])
    y0, y1 = int(height * SEARCH_Y[0]), int(height * SEARCH_Y[1])

    # **先裁搜索区再算灰阶**：整屏 1080x2310 一遍要 230ms，裁掉四周后约 20ms。
    # 这一条很重要——真机取证（2026-12-10 `logs/run_20261210_093252.log`）里，
    # 广告是启动十几秒后才盖上来，只在启动那一瞬间探一次必然漏；要挂到每次
    # “等到一屏”的地方去探，就必须便宜到可以随手调用。
    gray = _gray(frame[y0:y1, x0:x1])
    white = (gray >= WHITE)
    size = max(3, int(round(expected * 1.2)))
    ratios = _box_ratio(_integral(white), size)
    low, high = SPOT_WHITE
    # 按 step 抽样而不是逐像素：白点成片，隔几步总有一个落进候选
    step = max(4, int(expected) // 3)
    offset = size // 2
    spots = []
    for row in range(0, ratios.shape[0], step):
        for col in range(0, ratios.shape[1], step):
            if low <= ratios[row, col] <= high:
                spots.append((col + offset, row + offset))
    if not spots:
        return None

    centers = [_refine(gray, spot[0], spot[1], expected)
               for spot in _thin(spots, max(4, int(expected * 1.5)))]
    cx = np.array([center[0] for center in centers], dtype=np.float64)
    cy = np.array([center[1] for center in centers], dtype=np.float64)
    radii = np.arange(max(6.0, expected * RING_SPAN[0]),
                      expected * RING_SPAN[1], 2.0)
    ring_r, ring_frac, cover = _measure_ring(gray, cx, cy, radii)
    ok = ((ring_frac >= RING_PEAK) & (cover >= RING_COVER)
          & _mask_around(gray, cx, cy, ring_r))
    if not ok.any():
        return None
    score = np.where(ok, cover + ring_frac * 0.1, -1.0)
    best = int(np.argmax(score))
    return (x0 + int(round(cx[best])), y0 + int(round(cy[best])))
