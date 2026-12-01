import QtQuick
import ".."

// 开关行：左文字（可带一行说明）+ 右侧自绘开关，整行可点。
// 开关不用 Controls 的 Switch 是因为 Basic 样式的拇指/轨道比例在
// 深色底上偏圆胖，MAA 的开关是 38x22 的细轨道。
//
// 行距与分隔（S10 反馈）：高度从 44/32 加到 46/58，行间留出呼吸；底部一条
// 浅灰虚线当分隔（参照微信设置页那种通栏细线）。`divider` 默认开着——同一张
// 卡片里连着几行时自动有分隔；单独一行、或一组里的最后一行把它关掉，
// 否则卡片底部会多出一条线。
Item {
    id: row

    property string text: ""
    property string description: ""
    property bool checked: false
    property bool enabled: true
    property bool divider: true
    signal toggled(bool checked)

    implicitHeight: row.description.length > 0 ? 58 : 46

    Rectangle {
        id: track
        width: 38
        height: 22
        radius: 11
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        color: !row.enabled ? Theme.pillBg
                            : (row.checked ? Theme.accent : Theme.pillBg)
        border.width: 1
        border.color: !row.enabled ? Theme.border
                                   : (row.checked ? Qt.lighter(Theme.accent, 1.1) : Theme.checkBorder)

        Rectangle {
            id: knob
            width: 16
            height: 16
            radius: 8
            y: 3
            x: row.checked ? track.width - width - 3 : 3
            color: !row.enabled ? Theme.muted : (row.checked ? "#FFFFFF" : Theme.muted)
            Behavior on x {
                NumberAnimation { duration: 120; easing.type: Easing.OutCubic }
            }
        }
    }

    Column {
        anchors.left: parent.left
        anchors.right: track.left
        anchors.rightMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2

        Text {
            width: parent.width
            text: row.text
            color: row.enabled ? Theme.text : Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontBody
            elide: Text.ElideRight
        }
        Text {
            width: parent.width
            visible: row.description.length > 0
            text: row.description
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
            elide: Text.ElideRight
        }
    }

    // 行间分隔：浅灰虚线，4 实 4 空，按行宽铺满（Repeater 比 Canvas 便宜）
    Item {
        id: ruler

        visible: row.divider
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1

        Repeater {
            model: Math.max(0, Math.ceil(ruler.width / 8))

            Rectangle {
                x: index * 8
                width: 4
                height: 1
                color: Theme.border
            }
        }
    }

    MouseArea {
        anchors.fill: parent
        cursorShape: row.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: {
            if (!row.enabled)
                return;
            row.checked = !row.checked;
            row.toggled(row.checked);
        }
    }
}
