import QtQuick
import QtQuick.Controls.Basic
import ".."

// 细滑条行：左标签 + 滑条 + 右侧数值，一行就是一个参数。
// 做成"行"而不是裸 Slider，是因为设置页里每个滑条都要 label 与数值，
// 组合写四遍比封装一次更容易漂移；value/from/to/stepSize 直接 alias 给内部 Slider。
Item {
    id: root

    property string label: ""
    property alias value: slider.value
    property alias from: slider.from
    property alias to: slider.to
    property alias stepSize: slider.stepSize
    property string suffix: ""
    property int valueDigits: 0            // 0 = 取整显示

    signal moved(real value)

    implicitWidth: 360
    implicitHeight: 30
    // 失能（S10：延时改成自动判定时那四条就不生效）要看得出来：
    // Qt 的 enabled 只管交互，颜色得自己压一档
    opacity: root.enabled ? 1.0 : 0.45

    function displayText() {
        var v = root.valueDigits > 0 ? root.value.toFixed(root.valueDigits)
                                     : String(Math.round(root.value));
        return v + root.suffix;
    }

    Text {
        id: caption
        width: Math.min(implicitWidth, Math.max(60, root.width * 0.34))
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        text: root.label
        color: Theme.ink
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontBody
        elide: Text.ElideRight
    }

    Text {
        id: readout
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: 52
        horizontalAlignment: Text.AlignRight
        text: root.displayText()
        color: Theme.text
        font.family: Theme.monoFamily
        font.pixelSize: Theme.fontSmall
    }

    Slider {
        id: slider
        anchors.left: caption.right
        anchors.right: readout.left
        anchors.leftMargin: 12
        anchors.rightMargin: 10
        anchors.verticalCenter: parent.verticalCenter
        implicitHeight: 24
        leftPadding: 0
        rightPadding: 0

        background: Rectangle {
            x: 0
            y: (slider.height - height) / 2
            width: slider.availableWidth
            height: 4
            radius: 2
            color: Theme.fieldBorder

            Rectangle {
                width: Math.round(slider.visualPosition * parent.width)
                height: parent.height
                radius: 2
                color: slider.enabled ? Theme.accent : Theme.muted
            }
        }

        handle: Rectangle {
            x: slider.visualPosition * (slider.availableWidth - width)
            y: (slider.height - height) / 2
            implicitWidth: slider.pressed || slider.hovered ? 16 : 14
            implicitHeight: implicitWidth
            radius: implicitWidth / 2
            color: slider.pressed ? Theme.accentDark
                                  : (slider.hovered ? Qt.lighter(Theme.accent, 1.1) : Theme.accent)
            border.width: 2
            border.color: Theme.card
        }

        onMoved: root.moved(root.value)
    }
}
