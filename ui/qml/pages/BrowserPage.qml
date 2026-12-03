import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtWebEngine
import ".."
import "../components"

// AI 网页页（V4 S6b）：把 8 个 AI 站点装进内置浏览器。
//
// 这一页承担三件事：
//
// 1. **登录态持久化**：`WebEngineProfile` 的 cookie / localStorage 落到
//    `<LOCALAPPDATA>/CleanHelper/webprofile`（路径由 ui/app.py 注入
//    `browserProfilePath` / `browserCachePath`），`ForcePersistentCookies`
//    保证关窗再开不用重新登录。
// 2. **隐藏不销毁**：Main.qml 用独立 Loader 载这一页，切页只是 visible=false，
//    页面与 JS 上下文都还活着——自动化在后台发问时不能把会话打断。
// 3. **JS 通道**：`evalTag` / `evalScript` 由 Python 的 `BrowserModel` 写，
//    这里 runJavaScript 跑完用 `evalFinished(tag, value)` 把结果送回去。
//    不用 `QMetaObject.invokeMethod` 调 QML function：QML 声明的 function
//    在元对象里没有签名，PySide 传 `Q_ARG` 会把进程直接崩掉（探针结论，
//    见 ui/browser.py 顶部注释）。
ColumnLayout {
    id: page

    objectName: "browserPage"
    spacing: Theme.gap

    // ---------- Python ↔ 页面 的 JS 通道 ----------
    property int evalTag: 0
    property string evalScript: ""

    signal evalFinished(int tag, var value)
    signal loadStateChanged(bool ok, string title)

    onEvalScriptChanged: {
        if (evalScript === "")
            return;
        // 先抓进局部变量：runJavaScript 的回调是异步的，等它回来时
        // evalTag 可能已经被下一次请求改掉（探针里三个结果的 tag 全是 3）。
        var script = evalScript;
        var tag = evalTag;
        // 立刻清空：同一段脚本第二次赋值时属性值没变，onChanged 不会触发，
        // 第二次 probe 就永远等不到回包。清空自己会再回调一次，上面那行兜住。
        page.evalScript = "";
        view.runJavaScript(script, function (value) {
            page.evalFinished(tag, value);
        });
    }

    readonly property string profileRoot: (typeof browserProfilePath !== "undefined")
                                          ? browserProfilePath : ""
    readonly property string cacheRoot: (typeof browserCachePath !== "undefined")
                                        ? browserCachePath : ""
    // 自动化期间把画面藏起来（params.json 的 browser_hidden_during_run）。
    // 只影响可见性：WebEngineView 仍在渲染树外活着，JS 照跑。
    readonly property bool hiddenByRun: (typeof Browser !== "undefined")
                                        && Browser.hidden
    readonly property bool engineReady: typeof Browser !== "undefined"

    // 站点按钮分两行：真机走通的（`adapted`）在第一行标「已适配」，其余
    // 另起一行标「未适配」——用户点之前就知道哪些能直接用。
    // 这里不用 JS 的 `Array.filter`：`Browser.sites` 从 Python 的 list 过来，
    // 不一定带数组方法；按下标遍历最稳。
    function sitesWhere(wanted) {
        var out = [];
        var list = page.engineReady ? Browser.sites : [];
        for (var i = 0; i < list.length; i++) {
            if ((list[i].adapted === true) === wanted)
                out.push(list[i]);
        }
        return out;
    }

    readonly property var adaptedSites: page.sitesWhere(true)
    readonly property var otherSites: page.sitesWhere(false)

    // 两行共用同一个 delegate（QML 的 Component 可以被多个 Repeater 复用）。
    // 用 Flow 而不是 RowLayout：窗口缩到最小（960px）时一行放不下，
    // RowLayout 会让最后一个溢出卡片（截图反馈 S10），Flow 自己折行。
    Component {
        id: siteChip

        Rectangle {
            id: chip

            readonly property bool active: modelData.id === Browser.siteId
            readonly property bool adapted: modelData.adapted === true

            objectName: "siteChip_" + modelData.id
            width: chipLabel.implicitWidth + 26
            height: 30
            radius: height / 2
            color: chip.active ? Theme.accentSoft : Theme.pillBg
            border.width: 1
            border.color: chip.active ? Theme.accent : Theme.pillBorder
            // 未适配的站点淡一点：仍能点（用户可以自己试），但一眼看出区别
            opacity: chip.adapted ? 1.0 : 0.75

            Text {
                id: chipLabel

                objectName: "siteChipLabel_" + modelData.id
                anchors.centerIn: parent
                text: (chip.adapted ? "已适配 " : "未适配 ") + modelData.name
                color: chip.active ? Theme.accent : Theme.ink
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
            }

            MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: Browser.selectSite(modelData.id)
            }
        }
    }

    // ---------- 标题 ----------
    Column {
        spacing: 2

        Text {
            text: "AI 网页"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontTitle
            font.bold: true
        }

        Text {
            text: "内置浏览器：每个站点登录一次就记住，重启不用再登；" +
                  "答完一题会按页面状态判断是否写完，不再死等固定秒数。"
            color: Theme.muted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSmall
        }
    }

    // ---------- 站点与状态 ----------
    Card {
        Layout.fillWidth: true
        spacing: 10

        Column {
            width: parent.width
            spacing: 8

            Flow {
                width: parent.width
                spacing: 8
                visible: page.adaptedSites.length > 0

                Repeater {
                    objectName: "adaptedSitesRepeater"
                    model: page.adaptedSites
                    delegate: siteChip
                }
            }

            Flow {
                width: parent.width
                spacing: 8
                visible: page.otherSites.length > 0

                Repeater {
                    objectName: "otherSitesRepeater"
                    model: page.otherSites
                    delegate: siteChip
                }
            }
        }

        RowLayout {
            width: parent.width
            spacing: 10

            StatusPill {
                text: Browser.loading ? "载入中…"
                                      : (Browser.ready ? "页面就绪" : "未启动")
                tone: Browser.loading ? "busy" : (Browser.ready ? "ok" : "idle")
            }

            Text {
                Layout.fillWidth: true
                text: page.engineReady ? Browser.status : "内置浏览器未接入"
                elide: Text.ElideRight
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
            }

            PrimaryButton {
                text: "重新载入"
                secondary: true
                enabled: page.engineReady && Browser.ready
                onClicked: Browser.reload()
            }
        }

        Text {
            width: parent.width
            text: page.engineReady ? Browser.url : ""
            color: Theme.muted
            font.family: Theme.monoFamily
            font.pixelSize: Theme.fontSmall
            elide: Text.ElideRight
        }
    }

    // ---------- 浏览器本体 ----------
    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        color: Theme.card
        radius: Theme.radius
        border.width: 1
        border.color: Theme.border
        clip: true

        // profile 只能在 QML 里声明：页面创建之后再 setProfile 是不支持的
        // 操作（探针里进程直接崩在随后的 JS 调用上）。
        WebEngineProfile {
            id: profile

            storageName: "cleanhelper"
            offTheRecord: false
            persistentCookiesPolicy: WebEngineProfile.ForcePersistentCookies
            persistentStoragePath: page.profileRoot
            cachePath: page.cacheRoot
        }

        WebEngineView {
            id: view

            objectName: "browserView"
            anchors.fill: parent
            anchors.margins: 1
            visible: !page.hiddenByRun
            profile: profile

            onLoadingChanged: function (request) {
                if (request.status === WebEngineView.LoadStartedStatus) {
                    Browser.notifyLoading(true);
                } else if (request.status === WebEngineView.LoadSucceededStatus) {
                    Browser.notifyLoading(false);
                    page.loadStateChanged(true, view.title);
                } else if (request.status === WebEngineView.LoadFailedStatus) {
                    Browser.notifyLoading(false);
                    page.loadStateChanged(false, request.errorString);
                }
            }

            Component.onCompleted: {
                if (page.engineReady && Browser.url !== "")
                    view.url = Browser.url;
                if (page.engineReady)
                    Browser.attachView(page);
            }

            // 页面被删时把 Python 侧的引用摘掉，否则 BrowserModel 会留一个
            // 指向已删对象的指针（切页不会走到这里，卸载才回来）。
            Component.onDestruction: {
                if (typeof Browser !== "undefined")
                    Browser.detach();
            }
        }

        // 自动化期间盖一层说明：画面藏起来，页面与 JS 上下文都还在。
        Rectangle {
            anchors.fill: parent
            visible: page.hiddenByRun
            color: Theme.bg

            ColumnLayout {
                anchors.centerIn: parent
                width: Math.min(parent.width - 80, 420)
                spacing: 10

                Text {
                    Layout.fillWidth: true
                    text: "自动化运行中，浏览器已隐藏"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    horizontalAlignment: Text.AlignHCenter
                }

                Text {
                    Layout.fillWidth: true
                    text: "页面仍在后台运行，会话不会中断；需要人工接管时点下面的按钮。"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }

                PrimaryButton {
                    Layout.alignment: Qt.AlignHCenter
                    text: "显示浏览器"
                    onClicked: Browser.setHidden(false)
                }
            }
        }

        // 切站：url 不做属性绑定——`WebEngineView.url` 会被用户点链接改写，
        // 绑定一断就不再跟随站点。改用信号驱动，站点变了才导航。
        Connections {
            target: page.engineReady ? Browser : null

            function onSiteChanged() {
                if (Browser.url !== "")
                    view.url = Browser.url;
            }
        }
    }

    Text {
        Layout.fillWidth: true
        text: page.profileRoot !== ""
              ? "登录态与缓存：" + page.profileRoot
              : ""
        color: Theme.muted
        font.family: Theme.monoFamily
        font.pixelSize: Theme.fontSmall
        elide: Text.ElideMiddle
    }
}
