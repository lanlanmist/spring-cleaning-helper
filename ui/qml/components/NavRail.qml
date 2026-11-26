import QtQuick
import ".."

// 左侧图标导航（72px 宽）：一列"图标 + 小字"，当前项有 3px 强调条与 accent 图标。
// 图标字形默认走 Segoe MDL2 Assets（Windows 自带图标字体，直接写 ▯ ✎ ≡ ⚙ 会缺字）；
// 换矢量图标时只改 iconFont 与 icon 的取值，接口不变。
Rectangle {
    id: rail

    property var items: []                 // [{ key, icon, label }]
    property string currentKey: ""
    property string iconFont: "Segoe MDL2 Assets"
    property int itemHeight: 60
    property int topMargin: 10

    signal activated(string key)

    implicitWidth: Theme.navWidth
    implicitHeight: column.implicitHeight + rail.topMargin * 2
    color: Theme.card

    // 与内容区之间的 1px 分隔
    Rectangle {
        anchors.right: parent.right
        width: 1
        height: parent.height
        color: Theme.border
    }

    Column {
        id: column
        y: rail.topMargin
        width: rail.width

        Repeater {
            model: rail.items

            delegate: Item {
                id: cell
                width: column.width
                height: rail.itemHeight

                readonly property bool active: modelData.key === rail.currentKey

                Rectangle {
                    visible: cell.active
                    x: 0
                    y: 12
                    width: 3
                    height: parent.height - 24
                    radius: 1.5
                    color: Theme.accent
                }

                Rectangle {
                    anchors.centerIn: parent
                    width: parent.width - 16
                    height: parent.height - 10
                    radius: Theme.radiusSmall
                    color: Theme.pillBg
                    opacity: mouse.containsMouse && !cell.active ? 0.7 : 0
                }

                Column {
                    anchors.centerIn: parent
                    spacing: 3

                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: modelData.icon
                        color: cell.active ? Theme.accent : Theme.ink
                        font.family: rail.iconFont
                        font.pixelSize: 16
                        horizontalAlignment: Text.AlignHCenter
                    }

                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: modelData.label
                        color: cell.active ? Theme.text : Theme.muted
                        font.family: Theme.fontFamily
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignHCenter
                    }
                }

                MouseArea {
                    id: mouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: rail.activated(modelData.key)
                }
            }
        }
    }
}
