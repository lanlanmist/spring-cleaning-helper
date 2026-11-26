// 大扫除小助手 —— Qt 外壳主窗口（V4 S5.1 空壳）
//
// 这一拍只摆一个空窗口：底色、标题、居中占位文字。真正的骨架（左侧 72px
// 图标导航、内容区 16px 间距、状态胶囊）在 5.2 建好 Theme 单例与组件库后
// 再进来，届时本文件只剩「导航 + 堆叠页面」十几行。
//
// 尺寸默认值要与 ui/settings.py 的 DEFAULT_W/DEFAULT_H 对齐：这里只是让
// 第一帧就有合理的形状，实际几何由 Python 侧的 ui_window 记忆覆盖。
import QtQuick
import QtQuick.Window
import QtQuick.Controls

ApplicationWindow {
    id: root
    visible: true
    width: 1180
    height: 800
    minimumWidth: 960
    minimumHeight: 620
    title: "大扫除小助手"
    color: "#1A1A1C"          // MAA 观感的底色，Theme 建好后改读单例

    Column {
        anchors.centerIn: parent
        spacing: 14

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "大扫除小助手"
            color: "#E6E6E8"
            font.family: "Microsoft YaHei UI"
            font.pixelSize: 28
            font.bold: true
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Qt 外壳空壳 · V4 S5.1"
            color: "#8C8C94"
            font.family: "Microsoft YaHei UI"
            font.pixelSize: 14
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "页面与组件将在 S5.2~S5.4 迁入；当前请先关闭窗口，仍用 main.py 启动 Tk 版"
            color: "#6E6E76"
            font.family: "Microsoft YaHei UI"
            font.pixelSize: 12
        }
    }
}
