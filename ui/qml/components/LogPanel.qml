import QtQuick
import QtQuick.Controls.Basic
import ".."

// 日志面板：等宽字体、只增不减的追加接口 + 行数上限。
// 每行一个 ListView delegate（不可见就不实例化），比"一个超长 Text"在
// 几千行时不卡；maxLines 满了从头部按整段删除，避免 count 反复变化。
Rectangle {
    id: panel

    property int maxLines: 800
    property bool autoScroll: true
    property string emptyHint: "暂无日志"
    readonly property int count: model.count

    color: Theme.card
    radius: Theme.radiusSmall
    border.width: 1
    border.color: Theme.border
    clip: true

    /// 追加一行；超过 maxLines 时成批裁掉最早的行。
    function append(text) {
        model.append({ "line": text });
        if (model.count > maxLines) {
            var drop = model.count - maxLines;
            model.remove(0, drop);
        }
        if (autoScroll)
            view.positionViewAtEnd();
    }

    function clear() {
        model.clear();
    }

    /// 取第 i 行原文（测试与"另存日志"共用同一口径）。
    function lineAt(i) {
        if (i < 0 || i >= model.count)
            return "";
        return model.get(i).line;
    }

    function dump() {
        var out = [];
        for (var i = 0; i < model.count; i++)
            out.push(model.get(i).line);
        return out.join("\n");
    }

    ListModel { id: model }

    ListView {
        id: view
        anchors.fill: parent
        anchors.margins: 8
        clip: true
        model: model
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 400

        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            contentItem: Rectangle {
                implicitWidth: 6
                radius: 3
                color: Theme.thumb
                opacity: 0.9
            }
            background: Item {}
        }

        delegate: Text {
            width: view.width
            text: line
            color: Theme.ink
            font.family: Theme.monoFamily
            font.pixelSize: 12
            wrapMode: Text.WrapAnywhere
        }
    }

    Text {
        anchors.centerIn: parent
        visible: model.count === 0
        text: panel.emptyHint
        color: Theme.muted
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSmall
    }
}
