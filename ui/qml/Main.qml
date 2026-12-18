import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import CleanHelper 1.0
import "."
import "components"

// 外壳（V4 S5.4 起，S6b 加 AI 页）：左 72px 图标导航 + 中区按页懒加载 +
// 右侧竖屏预览。
//
// 页面只在这里"选"，内容全在 pages/ 下：`Loader.source` 换字符串时 Qt 才编译
// 那一页——首屏只编译设备页（S5.2 时 7 个组件 + 组件预览页要 1.29s，接近
// 1.5s 预算）。切页会把上一页销毁，所以页面不存状态：参数的真相在
// `Params`（ParamsModel）、日志在 `Logs`、设备在 `Devices`，三个都由
// ui/app.py 注入根上下文。
//
// 唯一的例外是 AI 页（S6b）：WebEngine 的会话（登录态、对话上下文）与页面
// 同寿，切走不能销毁，所以它走独立的 `browserLoader`，打开一次后就只切
// `visible`。
//
// 三个属性是 S5.1/S5.2 就在的对外契约（tests/test_qt_shell.py 断言）：
// themeKey / themeName / themeKeys；预览画布靠 objectName "previewCanvas" 找。
ApplicationWindow {
    id: root

    visible: true
    width: 1180
    height: 800
    minimumWidth: 960
    minimumHeight: 620
    title: "大扫除小助手"
    color: Theme.bg

    // 初始主题键由 ui/app.py 注入（rootContext 的 initialThemeKey）；
    // 改这个属性就能切主题，比从 Python 直接摸 singleton 简单，也方便测试。
    property string themeKey: (typeof initialThemeKey !== "undefined" ? initialThemeKey : "")
    onThemeKeyChanged: {
        if (themeKey !== "")
            Theme.setKey(themeKey);
    }

    property string themeName: Theme.label
    property var themeKeys: Theme.keys
    property string currentPage: "device"

    // 预览下方那行字的右半边：机型（HONOR V20 这种）而不是页面角色。
    // `canvas.role` 是“这一屏是什么”（question / result / ai / other，见
    // core/hooks.py），被当成机型读过一次；机型由 DeviceModel 连上时取
    // `ro.config.marketing_name`，取不到才退回页面角色（译成中文，别再把
    // 原始角色名 "other" 当成型号）。
    readonly property var roleNames: ({
        question: "答题页", result: "判分页", ai: "AI 画面", other: "当前画面"
    })
    function previewCaption() {
        if (typeof Devices !== "undefined" && Devices.modelName !== "")
            return Devices.modelName;
        return root.roleNames[canvas.role] || canvas.role;
    }
    // 图标用 Segoe MDL2 Assets 的码位（Win10/11 自带）；雅黑里没有这几个字形，
    // 直接写 ▯ ✎ ≡ ⚙ 会渲染成空白。若要去跨平台再换成矢量。
    property string iconFont: "Segoe MDL2 Assets"
    property var navItems: [
        { "key": "device", "icon": "\uE8EA", "label": "设备" },
        { "key": "browser", "icon": "\uE774", "label": "AI 网页" },
        { "key": "quiz", "icon": "\uE70F", "label": "答题" },
        { "key": "log", "icon": "\uE8A5", "label": "日志" },
        { "key": "settings", "icon": "\uE713", "label": "设置" }
    ]

    // 页名 → QML 文件（相对本文件）。Loader 按需编译，没进过的页不占首帧。
    readonly property var pageSources: ({
        device: "pages/DevicePage.qml",
        browser: "pages/BrowserPage.qml",
        quiz: "pages/QuizPage.qml",
        log: "pages/LogPage.qml",
        settings: "pages/SettingsPage.qml"
    })

    // AI 页一旦打开就不再卸载（页面与 WebEngine 会话同寿），切走只关 visible。
    // 冷载入要 4s 左右（QML 编译 + Chromium 起来），所以不许它落在启动路径上：
    // 第一次点 AI 页才置位，`browserLoader` 那时才编译。
    property bool browserOpened: false
    // 最近一个"主区页"：切到 AI 页时 pageLoader 保持原页不重载，切回来还是它
    property string lastMainPage: "device"
    onCurrentPageChanged: {
        if (currentPage === "browser")
            browserOpened = true;
        else
            lastMainPage = currentPage;
    }

    // 设置页改主题时 Params.themeKey 先变，这里再把它转成 Theme.current。
    // typeof 兜底：单独载入 Main.qml（测试）时没有 Params 也不该报错。
    Connections {
        target: typeof Params !== "undefined" ? Params : null
        function onThemeKeyChanged() { root.themeKey = Params.themeKey }
    }

    // 窗口内 Esc：紧急停止。S21 起停止入口只剩这里与答题页的紧急停止按钮
    // （keyboard 的全局 Esc 钩子已移除：在别的程序里按 Esc 也会把答题停掉）。
    // 框选器打开时覆盖层自己抢焦点，它的 Esc 是“取消标定”，两者不冲突。
    Shortcut {
        sequence: "Esc"
        context: Qt.WindowShortcut
        enabled: typeof Automation !== "undefined" && Automation.running
        onActivated: Automation.stopWith("窗口内 Esc")
    }

    // 全屏标定覆盖层（S5.5）：独立顶层窗口，默认隐藏；
    // 由 ui/capture.py 在标定时显示，坐标也回到那里做像素换算。
    CaptureOverlay {
        id: captureOverlay
        objectName: "captureOverlay"
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        NavRail {
            Layout.fillHeight: true
            items: root.navItems
            iconFont: root.iconFont
            currentKey: root.currentPage
            onActivated: function (key) {
                root.currentPage = key;
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: Theme.gap
            spacing: Theme.gap

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                Loader {
                    id: pageLoader
                    objectName: "pageLoader"
                    anchors.fill: parent
                    visible: root.currentPage !== "browser"
                    source: root.pageSources[root.lastMainPage] !== undefined
                            ? root.pageSources[root.lastMainPage]
                            : root.pageSources.device
                }

                // 独立 Loader：active 一旦为真就不再变回假，页面与 JS 上下文
                // 常驻。`import QtWebEngine` 也只在这次编译时才加载。
                Loader {
                    id: browserLoader
                    objectName: "browserLoader"
                    anchors.fill: parent
                    active: root.browserOpened
                    visible: root.currentPage === "browser"
                    source: "pages/BrowserPage.qml"
                }
            }

            // ---------- 右栏：真机预览（S5.3） ----------
            // 帧由 ui/preview_source.py 的后台线程喂进来；画布本身是
            // ui/preview_item.py 的 PreviewItem（numpy → QImage，不走 PIL）。
            // 换页不重建这一栏：切页时画面不该闪一下。
            // 页面内容只给个隐含宽度时（日志页就只有一个 LogPanel），
            // RowLayout 会把富余宽度分给“没声明上限”的这一列，预览栏能涨到
            // 480 多 px。固定 272：多余宽度全归左边那页。
            ColumnLayout {
                Layout.preferredWidth: 272
                Layout.minimumWidth: 272
                Layout.maximumWidth: 272
                Layout.fillHeight: true
                spacing: 8

                Text {
                    text: "实时预览"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                // 手机屏幕是 9:20；用 maximumHeight 让它变窄时自动矮下去，
                // 宽高比靠 PreviewItem 内部等比铺满保证，这里只框个底。
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.maximumHeight: Math.round(width * 2400 / 1080)
                    color: Theme.card
                    radius: Theme.radius
                    border.width: 1
                    border.color: Theme.border
                    clip: true

                    PreviewItem {
                        id: canvas
                        objectName: "previewCanvas"
                        anchors.fill: parent
                        anchors.margins: 2
                    }

                    Text {
                        anchors.centerIn: parent
                        visible: !canvas.hasFrame
                        text: "等待设备画面"
                        color: Theme.muted
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSmall
                    }
                }

                Text {
                    Layout.fillWidth: true
                    text: canvas.hasFrame
                          ? canvas.frameSize + " · " + root.previewCaption()
                          : "未连接设备"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                    elide: Text.ElideRight
                }
            }
        }
    }
}
