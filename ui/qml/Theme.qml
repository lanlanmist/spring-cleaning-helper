pragma Singleton

// 主题单例：5 套主题。前 4 套的键名沿用 Tk 时代 ui_widgets.THEMES 的口径（那份
// Tk 实现已随 S5.5b 删除），按 MAA 观感平移到深色；第 5 套 `light` 是 MAA 的浅色
// 口径（白卡 + 浅灰底），Tk 侧没有对应项。
//
// 平移口径：MAA 的固定参数（底色 #1A1A1C / 卡片 #26262A / 圆角 8 / 强调 #4A9EFF）
// 落在深色基座上，4 套深色只换中性色倾向与强调色——这样 params.json 的 ui_theme
// 无需迁移，切主题仍是"整页换一套配色"，而不会一半浅色一半深色。
//
// 语义色（ok/warn/error）：含义不随主题变，但**色值要随底色变**——
// 亮绿亮橙在浅底上对比不足 3:1，字会糊；所以浅色主题在 palette 里给加深版，
// 深色四套不写这三个键、直接走下面的常量兜底。

import QtQuick

QtObject {
    // 色点按这个顺序从左到右排：浅色优先，深色（ink）第二，其余三套跟随。
    // 与 ui/theme.THEME_ORDER 逐项一致（测试会比对）。
    readonly property var keys: ["light", "ink", "taupe", "graphite", "green"]
    readonly property var labels: ({
        light: "MAA 浅色", ink: "深墨蓝", taupe: "暖驼棕", graphite: "石墨炭黑",
        green: "深墨绿"
    })

    // 由 Main.qml 从 params.ui_theme 写入（见 ui/theme.py 的 normalize）；
    // 初值即默认主题：浅色优先
    property string current: "light"

    function hasKey(key) {
        return palette[key] !== undefined;
    }

    /// 非法键回落默认（light）：QML 侧也要有与 theme.normalize 一致的口径，
    /// 否则 params 里一个拼错的键就会让所有颜色变 undefined。
    function setKey(key) {
        current = hasKey(key) ? key : "light";
    }

    readonly property var palette: ({
        taupe: {                              // 暖驼棕：中性色偏暖
            bg: "#1B1A18", card: "#262420", border: "#37332D",
            text: "#EAE7E2", ink: "#B6B0A6", muted: "#8B857A",
            accent: "#C08A5A", accent_dark: "#A2713F", accent_soft: "#33291F",
            pill_bg: "#2E2A25", pill_border: "#3A352E",
            check_border: "#4A443B", field_border: "#3C372F",
            thumb: "#4F483F", thumb_hover: "#6A6156"
        },
        ink: {                                // 深墨蓝：MAA 原始参数（深色原味，S5.2c 起默认改为 light）
            bg: "#1A1A1C", card: "#26262A", border: "#35353A",
            text: "#E8E8EA", ink: "#B4B4BC", muted: "#8A8A92",
            accent: "#4A9EFF", accent_dark: "#3579D0", accent_soft: "#1E2A38",
            pill_bg: "#2E2E33", pill_border: "#3A3A40",
            check_border: "#4A4A52", field_border: "#3C3C42",
            thumb: "#4E4E56", thumb_hover: "#6A6A74"
        },
        graphite: {                           // 石墨炭黑：中性色最冷、强调色去饱和
            bg: "#191A1B", card: "#242628", border: "#33363A",
            text: "#E6E8EA", ink: "#B0B5B9", muted: "#878C91",
            accent: "#9AA6B2", accent_dark: "#7C8792", accent_soft: "#2A2E33",
            pill_bg: "#2C2F32", pill_border: "#383C40",
            check_border: "#484D52", field_border: "#3A3E42",
            thumb: "#4C5156", thumb_hover: "#666C72"
        },
        green: {                              // 深墨绿
            bg: "#181A18", card: "#232723", border: "#333933",
            text: "#E6EAE6", ink: "#B0B8B0", muted: "#868F86",
            accent: "#4CAF7D", accent_dark: "#3A8C63", accent_soft: "#1D2C24",
            pill_bg: "#2A3029", pill_border: "#363D35",
            check_border: "#465046", field_border: "#38403A",
            thumb: "#4A524B", thumb_hover: "#647067"
        },
        light: {                              // MAA 浅色：白卡 + 浅灰底，强调仍 #4A9EFF
            bg: "#F4F4F6", card: "#FFFFFF", border: "#E2E2E7",
            text: "#1A1A1C", ink: "#4C4C54", muted: "#85858F",
            accent: "#4A9EFF", accent_dark: "#3579D0", accent_soft: "#E7F0FF",
            pill_bg: "#ECECF0", pill_border: "#DEDEE4",
            check_border: "#C8C8D0", field_border: "#DCDCE2",
            thumb: "#C6C6CE", thumb_hover: "#AEAEB8",
            // 浅底专用加深版：亮绿/亮橙/亮红在白底上读不清（< 4.5:1）
            ok: "#1B7F4B", warn: "#A9640F", error: "#C22F27"
        }
    })

    readonly property var c: palette[current] !== undefined ? palette[current] : palette.ink

    readonly property color bg: c.bg
    readonly property color card: c.card
    readonly property color border: c.border
    readonly property color text: c.text
    readonly property color ink: c.ink
    readonly property color muted: c.muted
    readonly property color accent: c.accent
    readonly property color accentDark: c.accent_dark
    readonly property color accentSoft: c.accent_soft
    readonly property color pillBg: c.pill_bg
    readonly property color pillBorder: c.pill_border
    readonly property color checkBorder: c.check_border
    readonly property color fieldBorder: c.field_border
    readonly property color thumb: c.thumb
    readonly property color thumbHover: c.thumb_hover

    // 语义色：深色四套共用这组常量，浅色主题在 palette 里覆盖成加深版
    readonly property color ok: c.ok !== undefined ? c.ok : "#4CAF7D"
    readonly property color warn: c.warn !== undefined ? c.warn : "#E0A33E"
    readonly property color error: c.error !== undefined ? c.error : "#E5534B"
    readonly property color info: accent

    // 尺寸与字号：MAA 观感固定参数
    readonly property int radius: 8
    readonly property int radiusSmall: 6
    readonly property int navWidth: 72
    readonly property int gap: 16
    readonly property int pad: 16
    readonly property int fontTitle: 20
    readonly property int fontBody: 13
    readonly property int fontSmall: 11
    readonly property string fontFamily: "Microsoft YaHei UI"
    readonly property string monoFamily: "Consolas"

    readonly property string label: labels[current] !== undefined ? labels[current] : current
}
