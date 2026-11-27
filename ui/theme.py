"""主题键的归一化（Qt 外壳侧）。

颜色定义只有一处——`ui/qml/Theme.qml`；这里只管"哪个键合法"，免得
Python 与 QML 各写一份白名单（测试会断言两边的键与顺序逐项一致）。

5 套主题的键名沿用 V3 时代：`taupe` / `ink` / `graphite` / `green` 是原 4 套
（S5.2 按 MAA 观感平移成深色），`light` 是 S5.2b 追加的浅色口径。键名不变，
所以 params.json 里的 `ui_theme` 不需要迁移：同一个值在 V3 与 V4 下都指向
同一套"情绪"（暖驼棕 / 深墨蓝 / 石墨炭黑 / 深墨绿）。

S5.2c 起：`light` 是**默认主题**（开箱浅色），且 `THEME_ORDER` 同时决定颜色
圆点的展示顺序——浅色第一、深色（ink）第二，其余三套跟在后面。
"""

# 色点展示顺序：浅色优先，其次是深墨蓝（MAA 深色原味），再是其余三套
THEME_ORDER = ("light", "ink", "taupe", "graphite", "green")
DEFAULT_THEME = "light"        # 开箱浅色（用户 2026-11-26 指定）


def normalize(key):
    """合法键原样返回，其余（含 None / 非字符串 / 大小写不符）一律回落默认。"""
    return key if isinstance(key, str) and key in THEME_ORDER else DEFAULT_THEME


def from_params(raw):
    """从 params 字典里取主题键；缺键或坏值回落默认。"""
    return normalize(raw.get("ui_theme") if isinstance(raw, dict) else None)


def index_of(key):
    """键在 5 套主题里的次序（给 NavRail / 色点用）；坏值按默认算。"""
    return THEME_ORDER.index(normalize(key))
