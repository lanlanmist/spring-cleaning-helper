import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import ".."
import "../components"

// 日志页（V4 S5.4）：行存在 `Logs`（LogModel）里，页面只负责显示。
//
// 与 Tk 的区别：Tk 的日志是 Text 控件里的字，控件重建时靠 dump() 抢救；
// 这里的页面会被 Loader 销毁重建，所以进页面时先用 `Logs.lines` 铺一遍，
// 之后靠 `Logs.appended` 逐行追（模型侧有 800 行上限，与 LogPanel 一致）。
ColumnLayout {
    id: page

    spacing: Theme.gap

    function reload() {
        panel.clear();
        var lines = Logs.lines;
        for (var i = 0; i < lines.length; i++)
            panel.append(lines[i]);
    }

    Component.onCompleted: reload()

    Connections {
        target: Logs
        function onAppended(text) { panel.append(text) }
        function onCleared() { panel.clear() }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 10

        Column {
            spacing: 2

            Text {
                text: "日志"
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontTitle
                font.bold: true
            }

            Text {
                text: "最多保留 " + Logs.maxLines + " 行；切页不会丢"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
            }
        }

        Item { Layout.fillWidth: true }

        Text {
            text: panel.count + " 行"
            color: Theme.muted
            font.family: Theme.monoFamily
            font.pixelSize: Theme.fontSmall
        }

        PrimaryButton {
            text: "清空"
            secondary: true
            enabled: panel.count > 0
            onClicked: Logs.clear()
        }
    }

    LogPanel {
        id: panel
        Layout.fillWidth: true
        Layout.fillHeight: true
        emptyHint: "暂无日志：刷新设备、连接手机后这里会出现每一步的结果"
    }
}
