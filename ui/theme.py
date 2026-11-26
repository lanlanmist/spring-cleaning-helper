"""主题键的归一化（Qt 外壳侧）。

颜色定义只有一处——`ui/qml/Theme.qml`；这里只管"哪个键合法"，免得
Python 与 QML 各写一份白名单（测试会断言它与 `ui_widgets.THEMES` 的键集合一致）。

V4 S5.2 把 Tk 的 4 套浅色主题按 MAA 观感平移到深色，**键名与顺序不变**，
所以 params.json 里的 `ui_theme` 不需要迁移：同一个值在 Tk 与 Qt 下
都指向同一套"情绪"（暖驼棕 / 深墨蓝 / 石墨炭黑 / 深墨绿）。
"""

THEME_ORDER = ("taupe", "ink", "graphite", "green")
DEFAULT_THEME = "ink"          # Qt 侧默认对应 MAA 的主强调 #4A9EFF


def normalize(key):
    """合法键原样返回，其余（含 None / 非字符串 / 大小写不符）一律回落默认。"""
    return key if isinstance(key, str) and key in THEME_ORDER else DEFAULT_THEME


def from_params(raw):
    """从 params 字典里取主题键；缺键或坏值回落默认。"""
    return normalize(raw.get("ui_theme") if isinstance(raw, dict) else None)


def index_of(key):
    """键在 4 套主题里的次序（给 NavRail / 色点用）；坏值按默认算。"""
    return THEME_ORDER.index(normalize(key))
