import QtQuick

// 全屏框选覆盖层（V4 S5.5）：替代 Tk 时代的 gui_selectors。
//
// 只在标定外部 AI 窗口时出现，覆盖主屏、半透明、置顶：
//   pointMode=false  拖拽画矩形（框选 AI 页面区 → 得到屏幕矩形）
//   pointMode=true   单击取一个坐标（输入框 / 发送键 / 滚轮位置）
// Esc 取消整次标定。窗口本身不存结果：鼠标松开就调 Capture 的槽，
// 坐标换算（逻辑像素 → 物理像素）与"存到哪一项"全在 Python 侧，
// 这里只管画框与报点。
//
// 之所以是独立 Window 而不是主窗口里的一层 Item：要标定的是**外部** AI
// 窗口，覆盖层必须盖住整个桌面，主窗口内的 Item 做不到。
//
// “全屏”不在这里写 `visibility: Window.FullScreen`——它会与 `visible`
// 抢占同一个属性并报 QML 警告；实际尺寸由 `ui/capture.py` 按所在屏幕
// 的 geometry 设好再 show（逻辑坐标，与 QML 的鼠标坐标同一量纲）。
Window {
    id: overlay

    objectName: "captureOverlay"
    visible: false
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
    // 不透明的纯黑 + 窗口整体半透明（Python 侧 setOpacity）：真机实测
    // `Window.color` 的 alpha 与内部半透明 Rectangle 都会在拖拽重绘后
    // 失效（整屏突然变亮），而窗口不透明度是 Windows 分层窗口原生支持的，
    // 和 Tk 时代的 `attributes("-alpha", 0.3)` 是同一机制。
    color: "#000000"
    title: "标定"

    // 由 ui/capture.py 在打开前写入
    property bool pointMode: false
    property string hint: ""

    // 每次打开都把上一条框痕清掉，并抢到键盘焦点（Esc 才能取消）
    onVisibleChanged: {
        if (visible) {
            mouse.fromX = 0;
            mouse.fromY = 0;
            rubber.visible = false;
            mouse.forceActiveFocus();
        }
    }

    // 半透明黑遮罩由窗口不透明度提供（见上方 color 处的说明），
    // 这里不再堆一层 Rectangle——它会和窗口背景叠成两倍黑。

    MouseArea {
        id: mouse

        anchors.fill: parent
        hoverEnabled: true
        focus: true
        cursorShape: overlay.pointMode ? Qt.PointingHandCursor : Qt.CrossCursor

        property real fromX: 0
        property real fromY: 0
        property real toX: 0
        property real toY: 0

        onPressed: function (e) {
            fromX = e.x;
            fromY = e.y;
            toX = e.x;
            toY = e.y;
            rubber.x = e.x;
            rubber.y = e.y;
            rubber.width = 0;
            rubber.height = 0;
            rubber.visible = !overlay.pointMode;
        }

        onPositionChanged: function (e) {
            if (!pressed)
                return;
            toX = e.x;
            toY = e.y;
            rubber.x = Math.min(fromX, toX);
            rubber.y = Math.min(fromY, toY);
            rubber.width = Math.abs(toX - fromX);
            rubber.height = Math.abs(toY - fromY);
            sizeText.text = Math.round(rubber.width) + " × " + Math.round(rubber.height);
        }

        onReleased: function (e) {
            rubber.visible = false;
            if (overlay.pointMode) {
                Capture.submitPoint(e.x, e.y);
                return;
            }
            Capture.submitRegion(Math.min(fromX, e.x), Math.min(fromY, e.y),
                                 Math.max(fromX, e.x), Math.max(fromY, e.y));
        }

        Keys.onEscapePressed: Capture.cancel()
    }

    // 拖拽中的虚框：红色描边 + 极淡填充，与 Tk 版的观感一致
    Rectangle {
        id: rubber

        visible: false
        color: "#22FF3B30"
        border.width: 2
        border.color: "#FF3B30"

        Text {
            id: sizeText

            anchors.left: parent.left
            anchors.top: parent.top
            anchors.topMargin: 4
            anchors.leftMargin: 6
            color: "#FF6B61"
            font.pixelSize: 14
        }
    }

    Rectangle {
        id: hintBox

        anchors.horizontalCenter: parent.horizontalCenter
        y: Math.round(parent.height * 0.14)
        width: hintText.implicitWidth + 40
        height: hintText.implicitHeight + 24
        color: "#CC000000"
        radius: 8
        border.width: 1
        border.color: "#FF3B30"

        Text {
            id: hintText

            anchors.centerIn: parent
            text: overlay.hint + "\n（按 Esc 取消）"
            color: "#66FF66"
            font.pixelSize: 20
            font.bold: true
            horizontalAlignment: Text.AlignHCenter
        }
    }
}
