import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import ".."
import "../components"

// 设置页（V4 S5.4 起，S6b-2 加 AI 来源）：延时参数 + AI 来源 + 保存选项 + 配色。
//
// 绑定方向是**单向拉取 + 单向写回**，不是 `value: Params.xxx` 那种双向绑定：
// QML 控件的属性一旦被用户拖动/点击就会打断绑定，之后再从 Python 改值
// 界面不再跟着变。所以这里统一用 pull() 把 Params 的值压回控件，
// `onMoved` / `onToggled` 只负责写 Params。真相始终只有一份（Python 侧），
// 页面被 Loader 销毁重建时 pull() 一次就还原。
//
// 写盘不在这里做：ParamsModel 自己攒 800ms 防抖后原子写 params.json。
ColumnLayout {
    id: page

    spacing: Theme.gap

    function pull() {
        if (Math.round(aiWaitSlider.value) !== Params.aiWait)
            aiWaitSlider.value = Params.aiWait;
        if (Math.round(clickSlider.value) !== Params.clickResponse)
            clickSlider.value = Params.clickResponse;
        if (Math.round(stepSlider.value) !== Params.step)
            stepSlider.value = Params.step;
        if (Math.round(settleSlider.value) !== Params.scrollSettle)
            settleSlider.value = Params.scrollSettle;
        if (Math.round(reconnectSlider.value) !== Params.reconnectTimeout)
            reconnectSlider.value = Params.reconnectTimeout;

        // 开关是“按参数固定等待”，与 `Params.delayAuto`（True = 自动）反向
        if (delayAutoToggle.checked !== !Params.delayAuto)
            delayAutoToggle.checked = !Params.delayAuto;
        if (recToggle.checked !== Params.saveRecords)
            recToggle.checked = Params.saveRecords;
        if (resultToggle.checked !== Params.saveResultScreens)
            resultToggle.checked = Params.saveResultScreens;
        if (questionToggle.checked !== Params.saveQuestionScreens)
            questionToggle.checked = Params.saveQuestionScreens;
        if (scrollToggle.checked !== Params.autoScroll)
            scrollToggle.checked = Params.autoScroll;
        if (topmostToggle.checked !== Params.topmost)
            topmostToggle.checked = Params.topmost;
        if (hiddenToggle.checked !== Params.browserHidden)
            hiddenToggle.checked = Params.browserHidden;
    }

    Component.onCompleted: pull()

    Connections {
        target: Params
        function onChanged(key) { page.pull() }
    }

    Column {
        spacing: 2

        Text {
            text: "设置"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontTitle
            font.bold: true
        }

        Text {
            text: "改动后 800ms 自动写入 params.json；只写界面管得到的键，ocr_engine、窗口位置这类手调项原样保留。"
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
        }
    }

    ScrollView {
        id: scroller
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        Column {
            width: scroller.availableWidth
            spacing: Theme.gap

            // ---------- 延时参数 ----------
            Card {
                width: parent.width
                spacing: 8

                Text {
                    text: "延时参数"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                // 固定等待 / 自动判定（S10）：**开=按下面四个数字**，关=程序自己判
                // （AI 回答等页面稳定就取）。开关控制的就是它下面那四条滑条，
                // 所以极性按“打开就让滑条生效”来，别写反（`Params.delayAuto`
                // 是反向的：True = 自动）。
                ToggleRow {
                    id: delayAutoToggle
                    objectName: "settingsDelayFixed"
                    divider: false
                    width: parent.width
                    text: "按下面的参数固定等待"
                    description: "关掉（默认）时由程序自动判定：AI 回答等页面稳定就取；打开后下面四项生效"
                    onToggled: function (on) { Params.delayAuto = !on }
                }

                SlimSlider {
                    id: aiWaitSlider
                    width: parent.width
                    label: "AI 回答等待"
                    from: 3000
                    to: 60000
                    stepSize: 500
                    suffix: "ms"
                    enabled: !Params.delayAuto
                    onMoved: Params.aiWait = Math.round(value)
                }

                SlimSlider {
                    id: clickSlider
                    width: parent.width
                    label: "点击后响应等待"
                    from: 200
                    to: 10000
                    stepSize: 100
                    suffix: "ms"
                    enabled: !Params.delayAuto
                    onMoved: Params.clickResponse = Math.round(value)
                }

                SlimSlider {
                    id: stepSlider
                    width: parent.width
                    label: "操作间微延迟"
                    from: 50
                    to: 3000
                    stepSize: 50
                    suffix: "ms"
                    enabled: !Params.delayAuto
                    onMoved: Params.step = Math.round(value)
                }

                SlimSlider {
                    id: settleSlider
                    width: parent.width
                    label: "滚动后延时"
                    from: 200
                    to: 10000
                    stepSize: 100
                    suffix: "ms"
                    enabled: !Params.delayAuto
                    onMoved: Params.scrollSettle = Math.round(value)
                }
            }

            // ---------- 断线自愈（S8） ----------
            // 掉线不再当场停机：先按 2s 一次的节奏看设备、15s 一次重连，
            // 超过下面这个上限才真停（已答的题都已落盘）
            Card {
                width: parent.width
                spacing: 8

                Text {
                    text: "断线自愈"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                SlimSlider {
                    id: reconnectSlider
                    width: parent.width
                    label: "掉线后最多等待"
                    from: 1
                    to: 60
                    stepSize: 1
                    suffix: " 分钟"
                    onMoved: Params.reconnectTimeout = Math.round(value)
                }

                Text {
                    width: parent.width
                    text: "手机掉线时先暂停答题（状态显示“设备离线，正在重连 (n)”），"
                          + "每 2 秒看一次设备、每 15 秒重连一次；超过这个时间还没回来"
                          + "才停止任务，已答的题都已保存。"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                    wrapMode: Text.WordWrap
                }
            }

            // ---------- AI 答案来源 ----------
            // 二选一用两个按钮而不是开关：开关表达“打开/关掉”，而这里换的是
            // 两条不同管线，按钮上的选中态（实心）比轨道开合更好读。
            Card {
                width: parent.width
                spacing: 8

                Text {
                    text: "AI 答案来源（写入 params.json 的 ai_mode）"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                RowLayout {
                    width: parent.width
                    spacing: 8

                    PrimaryButton {
                        text: "内置浏览器"
                        secondary: Params.aiMode !== "browser"
                        onClicked: Params.aiMode = "browser"
                    }

                    PrimaryButton {
                        text: "外部 AI 窗口"
                        secondary: Params.aiMode !== "window"
                        onClicked: Params.aiMode = "window"
                    }

                    Item { Layout.fillWidth: true }
                }

                Text {
                    width: parent.width
                    text: Params.aiMode === "browser"
                          ? "题目发给“AI 网页”页里的会话，不需要标定；登录态存在本机 profile 里，切源不影响。"
                          : "沿用旧路：截外部 AI 窗口 → 剪贴板 + OCR，需先在答题页完成三项标定。"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                    wrapMode: Text.WordWrap
                }

                ToggleRow {
                    id: hiddenToggle
                    divider: false
                    width: parent.width
                    text: "运行期间隐藏内置浏览器"
                    description: "只在“内置浏览器”来源下生效；页面与登录态不动"
                    enabled: Params.aiMode === "browser"
                    onToggled: function (on) { Params.browserHidden = on }
                }
            }

            // ---------- 保存选项 ----------
            Card {
                width: parent.width
                spacing: 6

                Text {
                    text: "保存选项"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                ToggleRow {
                    id: recToggle
                    width: parent.width
                    text: "保存题目与答案（md + xlsx）"
                    description: "每点一次开始建一个 screenshots/时间戳/ 目录"
                    onToggled: function (on) { Params.saveRecords = on }
                }

                ToggleRow {
                    id: resultToggle
                    width: parent.width
                    text: "保存每题判分截图"
                    onToggled: function (on) { Params.saveResultScreens = on }
                }

                ToggleRow {
                    id: questionToggle
                    width: parent.width
                    text: "保存每题题目截图（排错用）"
                    description: "识别漏字时只能靠它定位，判分页布局不同对不上"
                    onToggled: function (on) { Params.saveQuestionScreens = on }
                }

                ToggleRow {
                    id: scrollToggle
                    width: parent.width
                    text: "自动滚动到页末"
                    description: "等 AI 作答完毕再往下滚，读回完整答案"
                    onToggled: function (on) { Params.autoScroll = on }
                }

                ToggleRow {
                    id: topmostToggle
                    divider: false
                    width: parent.width
                    text: "窗口置顶"
                    description: "外壳压在其他窗口之上（立即生效）"
                    onToggled: function (on) { Params.topmost = on }
                }
            }

            // ---------- 配色 ----------
            Card {
                width: parent.width
                spacing: 8

                Text {
                    text: "配色（写入 params.json 的 ui_theme）"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                // 用 RowLayout 而不是 Row：色点宽度交给布局均分，五套时代
                // 手算 `(parent.width - 间距) / n` 只要差几像素，第五个就会被
                // 卡片右缘切掉（真机截图里真被切了）。
                RowLayout {
                    width: parent.width
                    spacing: 8

                    Repeater {
                        model: Theme.keys

                        delegate: Rectangle {
                            readonly property bool selected: Params.themeKey === modelData

                            Layout.fillWidth: true
                            Layout.preferredWidth: 0
                            height: 52
                            radius: Theme.radiusSmall
                            color: "transparent"
                            border.width: selected ? 2 : 1
                            border.color: selected ? Theme.accent : Theme.border

                            Column {
                                anchors.centerIn: parent
                                spacing: 5

                                // 双层色点：外圈主题底色、内圈强调色（light 与 ink
                                // 的强调色都是 #4A9EFF，单层分不出哪套是浅色）
                                Rectangle {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    width: 16
                                    height: 16
                                    radius: 8
                                    color: Theme.palette[modelData].bg
                                    border.width: 1
                                    border.color: Theme.palette[modelData].border

                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: 7
                                        height: 7
                                        radius: 3.5
                                        color: Theme.palette[modelData].accent
                                    }
                                }

                                Text {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    text: Theme.labels[modelData]
                                    color: selected ? Theme.text : Theme.muted
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSmall
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Params.themeKey = modelData
                            }
                        }
                    }
                }
            }
        }
    }
}
