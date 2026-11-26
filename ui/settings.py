# -*- coding: utf-8 -*-
"""窗口几何记忆（V4 S5.1）。

Tk 外壳从来不落盘窗口位置：每次启动都是固定尺寸、由系统摆位。Qt 外壳要
记住「上次关在哪、多大、是否置顶」，而置顶键 `window_topmost` 早就在
params.json 里（Tk 时代就有），几何则新增一个 `ui_window` 键。

本模块刻意**不 import Qt**：尺寸钳制、离屏回中、类型容错都是纯数据规则，
可以在无显示环境（CI、offscreen）下单测；Qt 侧只负责读出来套到窗口上、
关窗时写回去。写盘沿用一个 `params.json` + 临时文件替换的原子写，与 Tk
的 `_write_params` 同一口径——两个外壳交替启动也不会互相抹键。
"""

import json
import os

# 低于这个尺寸窗口就没法用了（布局会挤爆），宁可回到默认
MIN_W, MIN_H = 960, 620
DEFAULT_W, DEFAULT_H = 1180, 800
# params.json 里的键名，也是 dict 里的四个字段
PARAM_KEY = "ui_window"
FIELDS = ("x", "y", "w", "h")


def _as_int(value):
    """参数可能被手改成字符串或 null；只接受能无损转成 int 的整数值。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("-").isdigit():
            return int(text)
    return None


def restore(raw, screen):
    """把 params 里的 `ui_window` 还原成可用的 (w, h, x, y)。

    `screen` 是 (x, y, w, h) 的可用区域（Qt 的 availableGeometry，已扣掉
    任务栏）。返回的 x/y 为 None 表示「交给系统居中」——第一次启动、或者
    上次记的位置已经不在这块屏幕上（换了显示器 / 分辨率变了）。
    """
    # 只有宽高需要保底；副屏在主屏左边时 x 本来就是负的，不能一起夹
    sx, sy, sw, sh = (int(v) for v in screen)
    sw, sh = max(1, sw), max(1, sh)
    data = raw if isinstance(raw, dict) else {}
    w = _as_int(data.get("w"))
    h = _as_int(data.get("h"))
    # 尺寸：非法或过小回默认，过大夹到屏幕（否则标题栏会被推出屏外拖不回来）
    if w is None or w < MIN_W:
        w = min(DEFAULT_W, sw)
    if h is None or h < MIN_H:
        h = min(DEFAULT_H, sh)
    w = min(w, sw)
    h = min(h, sh)
    x = _as_int(data.get("x"))
    y = _as_int(data.get("y"))
    if x is None or y is None or not _reachable(x, y, w, h, (sx, sy, sw, sh)):
        return w, h, None, None
    return w, h, x, y


def _reachable(x, y, w, h, screen, keep=120):
    """窗口左上角附近还有没有一块够抓的标题栏留在屏内。

    只要求「有交集」是不够的：露出 3 个像素的窗口和完全看不见没区别，
    用户也拖不回来。所以要求左上角往右下 keep×keep 的区域与屏幕有交集。
    """
    sx, sy, sw, sh = screen
    # 标题栏至少要有 keep 宽 x 24 高可点；用左上角点所在矩形近似判断
    box = (x, y, min(keep, w), 24)
    return (box[0] < sx + sw and box[0] + box[2] > sx
            and box[1] < sy + sh and box[1] + box[3] > sy)


def store(x, y, w, h):
    """把窗口几何收成一个可直接塞进 params 的 dict（都会被存成 int）。"""
    return {name: int(v) for name, v in zip(FIELDS, (x, y, w, h))}


def read_params(path):
    """读 params.json；缺失或损坏都返回空 dict（与 Tk 侧同口径）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_params(path, updates):
    """把 `updates` 合并进 params.json 后原子替换，其余键原样保留。

    读-改-写 + 临时文件替换，与 Tk 的 `_write_params` 同一口径；失败不抛，
    返回错误描述（成功返回 None）——参数存不下不值得挡启动或关窗。
    """
    data = read_params(path)
    data.update(updates)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return str(e)
    return None


def save_window_state(path, bounds):
    """只更新 `ui_window` 一个键，其余键原样保留后原子替换。

    失败不抛：窗口几何存不上下次回中即可，不值得为它挡启动或关窗。
    返回错误描述，成功返回 None。
    """
    return write_params(path, {PARAM_KEY: dict(bounds)})


def load_window_state(path, screen):
    """一步到位：读 params → 还原几何 → 返回 (w, h, x, y)。"""
    params = read_params(path)
    return restore(params.get(PARAM_KEY), screen)
