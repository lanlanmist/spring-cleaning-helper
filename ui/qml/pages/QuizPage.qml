import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import ".."
import "../components"

// 答题页（V4 S5.4 起）：运行状态 + 外部 AI 标定 + AI 指令（prompt）。
//
// 页面上所有状态都来自 `Automation`（`ui/automation_model.py`）：
// 标定四项是否就绪、在不在跑、已答几题、当前页面状态。页面自己不存，
// 切页被 Loader 销毁也不丢。
//
// 两个运行按钮**始终可点**（运行中除外）：缺设备、缺标定、缺滚动位置都由
// `Automation.start()` 判断并往日志页写一句——与 Tk 版一致，比禁用按钮
// 更好排错（用户能看到"到底缺什么"）。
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
            text: "连上设备、标定外部 AI 窗口后即可全自动答题；每条题目发出前会拼上下面的指令。"
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
        }
    }

    // ---------- 运行控制 ----------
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
                text: Automation.stateText
                tone: Automation.running ? "busy" : "idle"
            }

            StatusPill {
                text: Automation.calibrated ? "标定就绪" : "待标定"
                tone: Automation.calibrated ? "ok" : "warn"
            }

            Item { Layout.fillWidth: true }

            Text {
                text: Automation.running
                      ? "已答 " + Automation.answered + " 题"
                      : (Devices.serial.length > 0 ? Devices.serial : "—")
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
                enabled: !Automation.running
                onClicked: Automation.start()
            }

            PrimaryButton {
                text: "紧急停止 (Esc)"
                secondary: true
                danger: true
                enabled: Automation.running
                onClicked: Automation.stop()
            }

            Item { Layout.fillWidth: true }
        }
    }

    // ---------- 外部 AI 窗口标定 ----------
    Card {
        Layout.fillWidth: true
        spacing: 10

        RowLayout {
            width: parent.width
            spacing: 10

            Text {
                text: "外部 AI 窗口标定"
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                font.bold: true
            }

            Item { Layout.fillWidth: true }

            PrimaryButton {
                text: "一键标定"
                secondary: true
                enabled: !Automation.running
                onClicked: Automation.calibrateAll()
            }
        }

        RowLayout {
            width: parent.width
            spacing: 8

            PrimaryButton {
                text: "AI 页面区"
                secondary: true
                enabled: !Automation.running
                onClicked: Automation.calibratePage()
            }

            PrimaryButton {
                text: "输入框"
                secondary: true
                enabled: !Automation.running
                onClicked: Automation.calibrateInput()
            }

            PrimaryButton {
                text: "发送键"
                secondary: true
                enabled: !Automation.running
                onClicked: Automation.calibrateSend()
            }

            PrimaryButton {
                text: "滚动位置"
                secondary: true
                enabled: !Automation.running
                onClicked: Automation.calibrateScroll()
            }

            Item { Layout.fillWidth: true }
        }

        Text {
            width: parent.width
            text: Automation.calibrationText
            color: Automation.calibrated ? Theme.muted : Theme.warn
            font.family: Theme.monoFamily
            font.pixelSize: Theme.fontSmall
        }

        Text {
            width: parent.width
            text: "标定只在本次运行有效（不写盘）：框选时屏幕会变成半透明，拖出矩形或用鼠标点一下，按 Esc 取消。"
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
