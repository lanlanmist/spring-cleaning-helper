import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import ".."
import "../components"

// 设备页（V4 S5.4）：刷新 → 选一台 → 连接。
//
// 这一页只读 `Devices`（DeviceModel）的属性、只调它的槽：adb 是子进程，
// 列表要 1~3s、连接还要多跑几次 shell 与 scrcpy，都放在模型的工作线程里；
// 页面自己不存"选了谁"，否则切页（Loader 销毁控件）就丢了。
//
// scrcpy 勾选项的真相在 `Params.scrcpyOptions`：开关是"拉取"而不是绑定
// —— ToggleRow 点一下会自己改 checked，绑定会被打断，所以统一由 pull()
// 在进入页面与 Params 变化时把值压回控件（详见 SettingsPage 的说明）。
ColumnLayout {
    id: page

    spacing: Theme.gap

    function pull() {
        var opts = Params.scrcpyOptions;
        for (var i = 0; i < scrcpyRepeater.count; i++) {
            var row = scrcpyRepeater.itemAt(i);
            if (row)
                row.checked = opts.indexOf(row.optionKey) >= 0;
        }
    }

    Component.onCompleted: pull()

    Connections {
        target: Params
        function onChanged(key) { page.pull() }
    }

    Column {
        spacing: 2

        Text {
            text: "设备"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontTitle
            font.bold: true
        }

        Text {
            text: "手机需先开启 USB 调试并授权；连接会取分辨率与密度、追加下方勾选的系统设置、再启动 scrcpy 镜像。"
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
        }
    }

    Card {
        Layout.fillWidth: true
        spacing: 10

        RowLayout {
            width: parent.width
            spacing: 10

            Text {
                text: "已发现设备"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
            }

            Item { Layout.fillWidth: true }

            StatusPill {
                text: Devices.busy ? "处理中" : (Devices.connected ? "已连接"
                                                                  : "待机")
                tone: Devices.busy ? "busy" : (Devices.connected ? "ok" : "idle")
            }
        }

        // 设备列表：设备多时最多 140px，靠 ListView 自己滚
        Rectangle {
            width: parent.width
            height: Math.min(140, Math.max(52, deviceList.contentHeight + 8))
            radius: Theme.radiusSmall
            color: Theme.pillBg
            border.width: 1
            border.color: Theme.border
            clip: true

            ListView {
                id: deviceList
                anchors.fill: parent
                anchors.margins: 4
                clip: true
                spacing: 2
                model: Devices.devices

                delegate: Rectangle {
                    width: deviceList.width
                    height: 40
                    radius: Theme.radiusSmall
                    color: index === Devices.currentIndex ? Theme.accentSoft
                                                         : "transparent"

                    Column {
                        anchors.left: parent.left
                        anchors.leftMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 1

                        Text {
                            text: modelData.model
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontBody
                        }

                        Text {
                            text: modelData.serial
                            color: Theme.muted
                            font.family: Theme.monoFamily
                            font.pixelSize: Theme.fontSmall
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Devices.currentIndex = index
                    }
                }
            }

            Text {
                anchors.centerIn: parent
                visible: deviceList.count === 0
                text: Devices.busy ? "正在刷新…" : "点「刷新设备」查找手机"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
            }
        }

        RowLayout {
            width: parent.width
            spacing: 10

            PrimaryButton {
                text: "刷新设备"
                secondary: true
                enabled: !Devices.busy
                onClicked: Devices.refresh()
            }

            PrimaryButton {
                text: "连接"
                enabled: !Devices.busy && deviceList.count > 0
                onClicked: Devices.connectTo()
            }

            Item { Layout.fillWidth: true }
        }

        Text {
            width: parent.width
            text: Devices.status
            color: Theme.ink
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
            wrapMode: Text.WordWrap
        }
    }

    Card {
        Layout.fillWidth: true
        spacing: 6

        Text {
            text: "连接时附加"
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
        }

        Repeater {
            id: scrcpyRepeater
            model: Params.scrcpyChoices

            delegate: ToggleRow {
                // 选项键挂在行上，pull() 才能不问 modelData 就回填
                property string optionKey: modelData.key

                width: parent.width
                text: modelData.label
                // 一组行之间才有分隔：最后一行下面紧跟说明文字，不画线
                divider: index < scrcpyRepeater.count - 1
                onToggled: function (on) {
                    Params.setScrcpyOption(optionKey, on);
                }
            }
        }

        Text {
            width: parent.width
            text: "勾选项不会立刻生效：点「连接」时才拼进 scrcpy 参数并执行一次性的 adb 设置。"
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
            wrapMode: Text.WordWrap
        }
    }

    Item { Layout.fillHeight: true }
}
