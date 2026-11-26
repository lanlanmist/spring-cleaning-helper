import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import CleanHelper 1.0
import "."
import "components"

// 外壳首屏（S5.3 版）：左 72px 图标导航 + 组件区 + 右侧竖屏预览。
// 四页真实内容在 S5.4 落地，这里仍用一页"组件预览"把 7 个组件、5 套主题
// 与预览画布摆在真机上验收——组件参数定稿后，四页只是拼装。
ApplicationWindow {
    id: root

    visible: true
    width: 1180
    height: 800
    minimumWidth: 960
    minimumHeight: 620
    title: "大扫除小助手"
    color: Theme.bg

    // 初始主题键由 ui/app.py 注入（rootContext 的 initialThemeKey）；
    // 改这个属性就能切主题，比从 Python 直接摸 singleton 简单，也方便测试。
    property string themeKey: (typeof initialThemeKey !== "undefined" ? initialThemeKey : "")
    onThemeKeyChanged: {
        if (themeKey !== "")
            Theme.setKey(themeKey);
    }

    property string themeName: Theme.label
    property var themeKeys: Theme.keys
    property string currentPage: "device"
    // 图标用 Segoe MDL2 Assets 的码位（Win10/11 自带）；雅黑里没有这几个字形，
    // 直接写 ▯ ✎ ≡ ⚙ 会渲染成空白。若要去跨平台再换成矢量。
    property string iconFont: "Segoe MDL2 Assets"
    property var navItems: [
        { "key": "device", "icon": "\uE8EA", "label": "设备" },
        { "key": "quiz", "icon": "\uE70F", "label": "答题" },
        { "key": "log", "icon": "\uE8A5", "label": "日志" },
        { "key": "settings", "icon": "\uE713", "label": "设置" }
    ]

    RowLayout {
        anchors.fill: parent
        spacing: 0

        NavRail {
            Layout.fillHeight: true
            items: root.navItems
            iconFont: root.iconFont
            currentKey: root.currentPage
            onActivated: function (key) {
                root.currentPage = key;
            }
        }

        // 组件区（S5.2 的验收内容）+ 右栏预览（S5.3）
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: Theme.gap
            spacing: Theme.gap

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Theme.gap

                // ---------- 页头：标题 + 主题色点 ----------
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    ColumnLayout {
                        spacing: 2

                        Text {
                            text: "组件预览"
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontTitle
                            font.bold: true
                        }

                        Text {
                            text: "S5.3 · 当前页 " + root.currentPage + "，四页内容在 S5.4 落地；点色点换主题（只改内存，不写盘）"
                            color: Theme.muted
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSmall
                        }
                    }

                    Item { Layout.fillWidth: true }

                    Repeater {
                        model: root.themeKeys

                        delegate: Item {
                            width: 24
                            height: 24

                            // 双层色点：外圈是该主题的底色（浅色主题一眼能认出来，
                            // 否则 light 与 ink 的强调色都是 #4A9EFF，两个点长得一样）
                            Rectangle {
                                anchors.centerIn: parent
                                width: 18
                                height: 18
                                radius: 9
                                color: Theme.palette[modelData].bg
                                border.width: Theme.current === modelData ? 2 : 1
                                border.color: Theme.current === modelData ? Theme.text
                                                                        : Theme.palette[modelData].border

                                Rectangle {
                                    anchors.centerIn: parent
                                    width: 8
                                    height: 8
                                    radius: 4
                                    color: Theme.palette[modelData].accent
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Theme.setKey(modelData)
                            }
                        }
                    }
                }

                // ---------- 状态胶囊 + 按钮 ----------
                Card {
                    Layout.fillWidth: true
                    spacing: 14

                    RowLayout {
                        width: parent.width
                        spacing: 10

                        StatusPill { text: "已连接"; tone: "ok" }
                        StatusPill { text: "答题中"; tone: "busy" }
                        StatusPill { text: "待机"; tone: "idle" }
                        StatusPill { text: "超时"; tone: "warn" }
                        StatusPill { text: "断线"; tone: "error" }

                        Item { Layout.fillWidth: true }
                    }

                    RowLayout {
                        width: parent.width
                        spacing: 10

                        PrimaryButton { text: "开始答题" }
                        PrimaryButton { text: "次按钮"; secondary: true }
                        PrimaryButton { text: "停止"; danger: true }
                        PrimaryButton { text: "禁用"; enabled: false }

                        Item { Layout.fillWidth: true }
                    }
                }

                // ---------- 参数行：开关与滑条 ----------
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.gap

                    Card {
                        Layout.fillWidth: true
                        // preferredWidth 归零后两张卡均分；否则按 implicitWidth
                        // （滑条行 360）分，左侧开关卡会被挤成一条
                        Layout.preferredWidth: 0
                        spacing: 8

                        Text {
                            text: "选项"
                            color: Theme.muted
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSmall
                        }

                        ToggleRow {
                            width: parent.width
                            text: "保存每题截图"
                            description: "题面与选项各存一张，供回放审计"
                            checked: true
                        }

                        ToggleRow {
                            width: parent.width
                            text: "窗口置顶"
                            description: "外壳压在其他窗口之上"
                            checked: false
                        }

                        ToggleRow {
                            width: parent.width
                            text: "全局 Esc"
                            description: "不可用项示例"
                            checked: true
                            enabled: false
                        }
                    }

                    Card {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 0
                        spacing: 10

                        Text {
                            text: "延时参数"
                            color: Theme.muted
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSmall
                        }

                        SlimSlider {
                            width: parent.width
                            label: "AI 等待"
                            from: 3000
                            to: 30000
                            stepSize: 500
                            value: 15000
                            suffix: "ms"
                        }

                        SlimSlider {
                            width: parent.width
                            label: "每一步"
                            from: 100
                            to: 2000
                            stepSize: 50
                            value: 300
                            suffix: "ms"
                        }

                        SlimSlider {
                            width: parent.width
                            label: "滚动稳定"
                            from: 0.5
                            to: 5
                            stepSize: 0.1
                            value: 2
                            valueDigits: 1
                            suffix: "s"
                        }
                    }
                }

                // ---------- 日志 ----------
                Card {
                    Layout.fillWidth: true
                    spacing: 8

                    LogPanel {
                        width: parent.width
                        height: 240
                        Component.onCompleted: {
                            append("[10:24:31] 设备已连接  HUAWEI P60  1080x2400");
                            append("[10:24:33] OCR 就绪  engine=rapidocr  load=0.69s");
                            append("[10:24:36] 第 1 题  单选  4 个选项  识别 860ms");
                            append("[10:24:38] 作答 A  点击 (312, 1420)  置信度 0.98");
                            append("[10:24:41] 第 2 题  多选  5 个选项  →  A,B,D");
                        }
                    }
                }

                Item { Layout.fillHeight: true }
            }

            // ---------- 右栏：真机预览（S5.3） ----------
            // 帧由 ui/preview_source.py 的后台线程喂进来；画布本身是
            // ui/preview_item.py 的 PreviewItem（numpy → QImage，不走 PIL）。
            // 没连设备时这里只是一块占位，不影响其他组件验收。
            ColumnLayout {
                Layout.preferredWidth: 272
                Layout.fillHeight: true
                spacing: 8

                Text {
                    text: "实时预览"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                // 手机屏幕是 9:20；用 maximumHeight 让它变窄时自动矮下去，
                // 宽高比靠 PreviewItem 内部等比铺满保证，这里只框个底。
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.maximumHeight: Math.round(width * 2400 / 1080)
                    color: Theme.card
                    radius: Theme.radius
                    border.width: 1
                    border.color: Theme.border
                    clip: true

                    PreviewItem {
                        id: canvas
                        objectName: "previewCanvas"
                        anchors.fill: parent
                        anchors.margins: 2
                    }

                    Text {
                        anchors.centerIn: parent
                        visible: !canvas.hasFrame
                        text: "等待设备画面"
                        color: Theme.muted
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSmall
                    }
                }

                Text {
                    Layout.fillWidth: true
                    text: canvas.hasFrame
                          ? canvas.frameSize + " · " + canvas.role
                          : "未连接设备"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                    elide: Text.ElideRight
                }
            }
        }
    }
}
