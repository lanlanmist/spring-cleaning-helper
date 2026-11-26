import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import ".."
import "../components"

// 答题页（V4 S5.4）：运行状态 + AI 指令（prompt）。
//
// 运行控制的两个按钮**故意保持禁用**：启动一次任务除了参数还要先完成
// "外部 AI 窗口标定"（三个坐标 + 可选滚动位置），那套框选器在 S5.5 用
// QML 重写后才落地；现在放一个能点但只会报错的按钮比禁用更糟。
//
// prompt 是唯一一处"每次敲键都写回"的控件：ParamsModel 的 800ms 防抖就是
// 为它准备的（连续打字只落盘一次）。写回时带上等值判断，避免 pull() 把
// 光标弹回去。
ColumnLayout {
    id: page

    spacing: Theme.gap

    function pull() {
        if (promptArea.text !== Params.prompt)
            promptArea.text = Params.prompt;
    }

    Component.onCompleted: pull()

    Connections {
        target: Params
        function onPromptChanged() { page.pull() }
    }

    Column {
        spacing: 2

        Text {
            text: "答题"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontTitle
            font.bold: true
        }

        Text {
            text: "每条题目发出前会拼上这里的指令，告诉外部 AI 该用什么格式回答。"
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
        }
    }

    Card {
        Layout.fillWidth: true
        spacing: 12

        RowLayout {
            width: parent.width
            spacing: 10

            StatusPill {
                text: Devices.connected ? "已连接设备" : "未连接设备"
                tone: Devices.connected ? "ok" : "idle"
            }

            StatusPill {
                text: "待机"
                tone: "idle"
                withDot: false
            }

            Item { Layout.fillWidth: true }

            Text {
                text: Devices.serial.length > 0 ? Devices.serial : "—"
                color: Theme.muted
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fontSmall
            }
        }

        RowLayout {
            width: parent.width
            spacing: 10

            PrimaryButton {
                text: "启动全自动任务"
                enabled: false
            }

            PrimaryButton {
                text: "紧急停止 (Esc)"
                secondary: true
                enabled: false
            }

            Item { Layout.fillWidth: true }
        }

        Text {
            width: parent.width
            text: "启动逻辑排在 S5.5：要先有「外部 AI 窗口标定」的框选器（框选 AI 页面 / 输入框 / 发送键 / 滚动位置），"
                  + "否则任务无处发题。设备连接与参数已经就绪，框选器落地后这两个按钮即接线。"
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
            wrapMode: Text.WordWrap
        }
    }

    // ---------- AI 指令 ----------
    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        radius: Theme.radius
        color: Theme.card
        border.width: 1
        border.color: Theme.border

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Theme.pad
            spacing: 8

            Text {
                text: "AI 指令（prompt）"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
            }

            TextArea {
                id: promptArea
                Layout.fillWidth: true
                Layout.fillHeight: true

                color: Theme.text
                selectionColor: Theme.accent
                selectedTextColor: "#FFFFFF"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                wrapMode: TextArea.Wrap
                selectByMouse: true
                placeholderText: "例如：请给出答案。单选给出一个大写字母选项；多选选项间用逗号隔开："
                placeholderTextColor: Theme.muted
                leftPadding: 0
                topPadding: 0
                background: Rectangle { color: "transparent" }

                onTextChanged: {
                    if (text !== Params.prompt)
                        Params.prompt = text;
                }
            }
        }
    }
}
