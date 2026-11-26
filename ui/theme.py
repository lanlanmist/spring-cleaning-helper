"""主题键的归一化（Qt 外壳侧）。

颜色定义只有一处——`ui/qml/Theme.qml`；这里只管"哪个键合法"，免得
Python 与 QML 各写一份白名单（测试会断言两边的键与顺序逐项一致）。

V4 S5.2 把 Tk 的 4 套浅色主题按 MAA 观感平移到深色，**键名不变**，
所以 params.json 里的 `ui_theme` 不需要迁移：同一个值在 Tk 与 Qt 下
都指向同一套"情绪"（暖驼棕 / 深墨蓝 / 石墨炭黑 / 深墨绿）。

S5.2b 追加第 5 套 `light`（MAA 浅色口径）——它是 Qt 侧独有的键，Tk 没有对应项：
Tk 的 `apply_theme` 对未知键静默回落默认（taupe），不会崩；等 S5.5 删掉 Tk，
这个差就自然消失。因此这里不能要求"与 Tk 完全相等"，只能要求"Tk 那 4 个都在"。

S5.2c 起：`light` 是**默认主题**（开箱浅色），且 `THEME_ORDER` 同时决定预览页
色点的展示顺序——浅色第一、深色（ink）第二，其余三套跟在后面。
顺序是 UI 展示用，与 Tk 的 THEME_ORDER 无关，故单独用 `TK_KEYS` 表达迁移契约。
"""

# 色点展示顺序：浅色优先，其次是深墨蓝（MAA 深色原味），再是其余三套
THEME_ORDER = ("light", "ink", "taupe", "graphite", "green")
DEFAULT_THEME = "light"        # 开箱浅色（用户 2026-11-26 指定）

# Tk 侧的 4 个键（顺序与 ui_widgets.THEME_ORDER 一致）；S5.5 删 Tk 时连同本常量一起删
TK_KEYS = ("taupe", "ink", "graphite", "green")


def normalize(key):
    """合法键原样返回，其余（含 None / 非字符串 / 大小写不符）一律回落默认。"""
    return key if isinstance(key, str) and key in THEME_ORDER else DEFAULT_THEME


def from_params(raw):
    """从 params 字典里取主题键；缺键或坏值回落默认。"""
    return normalize(raw.get("ui_theme") if isinstance(raw, dict) else None)


def index_of(key):
    """键在 5 套主题里的次序（给 NavRail / 色点用）；坏值按默认算。"""
    return THEME_ORDER.index(normalize(key))


def tk_keys():
    """Tk 侧那 4 个键（不要求与 THEME_ORDER 前缀一致，顺序已按展示需要改过）。"""
    return TK_KEYS
