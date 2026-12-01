import QtQuick
import ".."

// 状态胶囊：圆点 + 短文字，用于"已连接 / 运行中 / 待机"这类一元状态。
// 只有圆点带语义色，底色一律走 pill_bg——状态多起来时不会花。
Rectangle {
    id: pill

    property string text: ""
    property string tone: "idle"      // idle / ok / warn / error / busy
    property bool withDot: true

    readonly property var tones: ({
        ok: Theme.ok, warn: Theme.warn, error: Theme.error,
        busy: Theme.accent, idle: Theme.muted
    })
    readonly property color dotColor: tones[pill.tone] !== undefined ? tones[pill.tone] : Theme.muted

    // 右侧留白比左侧宽：左边有圆点撑着，右边贴字会显得憋（截图反馈 S10）。
    // 左右按"视觉重心"配：有圆点时左边 9(点距) + 6(点) + 6(缝) = 21，右边给到 18；
    // 没圆点时左右都 12，纯对称。
    implicitWidth: label.implicitWidth + (pill.withDot ? 39 : 24)
    implicitHeight: 22
    radius: height / 2
    color: Theme.pillBg
    border.width: 1
    border.color: Theme.pillBorder

    Rectangle {
        id: dot
        visible: pill.withDot
        width: 6
        height: 6
        radius: 3
        x: 9
        anchors.verticalCenter: parent.verticalCenter
        color: pill.dotColor
    }

    Text {
        id: label
        x: pill.withDot ? 21 : 12
        anchors.verticalCenter: parent.verticalCenter
        text: pill.text
        color: Theme.ink
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSmall
    }
}
