import QtQuick
import QtQuick.Controls.Basic
import ".."

// 主按钮：强调色实心；secondary 时退成描边按钮，danger 用错误色。
// 用 Controls.Basic 的 Button 而不是自绘 MouseArea，是为了保留键盘焦点、
// 禁用态与 pressed 语义（S5.4 的设置页要能 Tab 过去）。
Button {
    id: control

    property bool secondary: false
    property bool danger: false

    implicitHeight: 34
    implicitWidth: Math.max(control.secondary ? 84 : 100, label.implicitWidth + 32)
    hoverEnabled: true
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontBody

    readonly property color solidColor: control.danger ? Theme.error : Theme.accent
    readonly property color solidHover: control.danger ? Qt.lighter(Theme.error, 1.12)
                                                       : Qt.lighter(Theme.accent, 1.12)
    readonly property color solidDown: control.danger ? Qt.darker(Theme.error, 1.2) : Theme.accentDark

    background: Rectangle {
        radius: Theme.radiusSmall
        color: {
            if (control.secondary) {
                if (!control.enabled)
                    return "transparent";
                return control.down ? Theme.pillBg : (control.hovered ? Theme.pillBg : "transparent");
            }
            if (!control.enabled)
                return Theme.pillBg;
            return control.down ? control.solidDown : (control.hovered ? control.solidHover : control.solidColor);
        }
        border.width: control.secondary ? 1 : 0
        border.color: control.hovered ? Theme.muted : Theme.border
    }

    contentItem: Text {
        id: label
        text: control.text
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        font: control.font
        // 禁用态背景已是中性 pillBg，文字必须跟着退成 muted；
        // 若继续用白字 + 半透明，浅色主题下就是白底白字（几乎不可见）
        color: !control.enabled ? Theme.muted
             : (control.secondary ? Theme.text : "#FFFFFF")
    }
}
