import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import ".."
import "../components"

// 答题页（V4 S5.4 起，S6b-2 加内置浏览器来源）：运行状态 + 答案来源 + AI 指令。
//
// 页面上所有状态都来自 `Automation`（`ui/automation_model.py`）：
// 答案来源模式、在不在跑、已答几题、当前页面状态；外部 AI 窗口那条还要
// 标定四项。页面自己不存，切页被 Loader 销毁也不丢。
//
// 两个运行按钮**始终可点**（运行中除外）：缺设备、缺标定/浏览器、缺滚动
// 位置都由 `Automation.start()` 判断并往日志页写一句——与 Tk 版一致，比禁用
// 按钮更好排错（用户能看到"到底缺什么"）。
//
// prompt 是唯一一处"每次敲键都写回"的控件：ParamsModel 的 800ms 防抖就是
// 为它准备的（连续打字只落盘一次）。写回时带上等值判断，避免 pull() 把
// 光标弹回去。
ScrollView {
    id: page
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

    // 切到 AI 网页页。不能硬写 root.currentPage：本页也会被单独载入（测试），
    // 那时根窗口没有这个属性，赋值会抛 TypeError
    function openBrowserPage() {
        var win = page.Window.window;
        if (win && typeof win.currentPage !== "undefined")
            win.currentPage = "browser";
    }

    function pull() {
        if (promptArea.text !== Params.prompt)
            promptArea.text = Params.prompt;
        if (essayPromptArea.text !== Params.essayPrompt)
            essayPromptArea.text = Params.essayPrompt;
    }

    /// 超能模式段回填：开关直接压值；步骤链只在没焦点时回填——用户正在敲
    /// 的时候每键归一化都会改写文本（尾部分隔符被吃掉），回填会把光标顶回去。
    function pullSupermode() {
        if (smToggle.checked !== Params.supermodeEnabled)
            smToggle.checked = Params.supermodeEnabled;
        if (smCdpToggle.checked !== Params.supermodeUseCdp)
            smCdpToggle.checked = Params.supermodeUseCdp;
        if (!stepsField.activeFocus
                && stepsField.text !== Params.supermodeStepsText)
            stepsField.text = Params.supermodeStepsText;
        if (!packageField.activeFocus
                && packageField.text !== Params.supermodePackage)
            packageField.text = Params.supermodePackage;
        if (!subjectsField.activeFocus
                && subjectsField.text !== Params.supermodeSubjects)
            subjectsField.text = Params.supermodeSubjects;
        if (!essaySubjectsField.activeFocus
                && essaySubjectsField.text !== Params.supermodeEssaySubjects)
            essaySubjectsField.text = Params.supermodeEssaySubjects;
    }

    /// 上限卡片回填：开关与滑条都只拉值，写回在 onToggled / onMoved 里。
    function pullLimit() {
        if (limitToggle.checked !== Params.questionLimitEnabled)
            limitToggle.checked = Params.questionLimitEnabled;
        if (Math.round(limitSlider.value) !== Params.questionLimit)
            limitSlider.value = Params.questionLimit;
    }

    Component.onCompleted: {
        pull();
        pullSupermode();
        pullLimit();
    }

    Connections {
        target: Params
        function onPromptChanged() { page.pull() }
        function onEssayPromptChanged() { page.pull() }
        function onSupermodeChanged() { page.pullSupermode() }
        function onQuestionLimitEnabledChanged() { page.pullLimit() }
        function onQuestionLimitChanged() { page.pullLimit() }
    }

    // 内容比窗口高：整页可滚（设置页同样做法）。S22 多了简答题一行与一段
    // 指令，1920x1009 的窗口里也放不下全部七张卡。
    ColumnLayout {
        width: page.availableWidth
        spacing: Theme.gap

        Column {
            spacing: 2

            Text {
                text: "答题"
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontTitle
                font.bold: true
            }

            Text {
                text: Automation.mode === "browser"
                      ? "连上设备即可全自动答题：题目发给“AI 网页”页里的会话，选择题读回复取字母、简答题读回复抄一段话；两类题各用下面自己的指令。"
                      : "连上设备、标定外部 AI 窗口后即可全自动答选择题；每条题目发出前会拼上下面的指令。"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
            }
        }

        // ---------- 运行控制 ----------
        Card {
            Layout.fillWidth: true
            spacing: 12

            RowLayout {
                width: parent.width
                spacing: 10

                StatusPill {
                    text: Devices.connected ? "已连接设备" : "未连接设备"
                    tone: Devices.connected ? "ok" : "idle"
                }

                StatusPill {
                    text: Automation.stateText
                    tone: Automation.running ? "busy" : "idle"
                }

                StatusPill {
                    text: Automation.mode === "browser"
                          ? (Browser.ready ? "浏览器就绪" : "浏览器未就绪")
                          : (Automation.calibrated ? "标定就绪" : "待标定")
                    tone: (Automation.mode === "browser" ? Browser.ready
                                                          : Automation.calibrated)
                          ? "ok" : "warn"
                }

                Item { Layout.fillWidth: true }

                Text {
                    text: Automation.running
                          ? "已答 " + Automation.answered + " 题"
                          : (Devices.serial.length > 0 ? Devices.serial : "—")
                    color: Theme.muted
                    font.family: Theme.monoFamily
                    font.pixelSize: Theme.fontSmall
                }
            }

            RowLayout {
                width: parent.width
                spacing: 10

                PrimaryButton {
                    text: "启动全自动任务"
                    enabled: !Automation.running
                    onClicked: Automation.start()
                }

                PrimaryButton {
                    text: "紧急停止 (Esc)"
                    secondary: true
                    danger: true
                    enabled: Automation.running
                    onClicked: Automation.stopWith("紧急停止按钮")
                }

                Item { Layout.fillWidth: true }
            }
        }

        // ---------- 内置浏览器作答（默认来源） ----------
        Card {
            objectName: "quizBrowserCard"
            Layout.fillWidth: true
            spacing: 10
            visible: Automation.mode === "browser"

            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    text: "内置浏览器作答"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    font.bold: true
                }

                Item { Layout.fillWidth: true }

                PrimaryButton {
                    text: "打开 AI 网页"
                    secondary: true
                    onClicked: page.openBrowserPage()
                }
            }

            Text {
                width: parent.width
                text: Browser.siteName.length > 0
                      ? "当前站点：" + Browser.siteName + "（" + Browser.status + "）"
                      : Browser.status
                color: Browser.ready ? Theme.muted : Theme.warn
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
            }

            Text {
                width: parent.width
                text: Params.browserHidden
                      ? "运行期间会自动隐藏浏览器画面（页面与登录态保持），任务结束后自动恢复；可在设置页关掉。"
                      : "运行期间浏览器保持可见，可在“AI 网页”页看到题目发出与回答过程。"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
            }
        }

        // ---------- 外部 AI 窗口标定（仅 window 模式） ----------
        Card {
            objectName: "quizCalibrationCard"
            Layout.fillWidth: true
            spacing: 10
            visible: Automation.mode === "window"

            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    text: "外部 AI 窗口标定"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    font.bold: true
                }

                Item { Layout.fillWidth: true }

                PrimaryButton {
                    text: "一键标定"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Automation.calibrateAll()
                }
            }

            RowLayout {
                width: parent.width
                spacing: 8

                PrimaryButton {
                    text: "AI 页面区"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Automation.calibratePage()
                }

                PrimaryButton {
                    text: "输入框"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Automation.calibrateInput()
                }

                PrimaryButton {
                    text: "发送键"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Automation.calibrateSend()
                }

                PrimaryButton {
                    text: "滚动位置"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Automation.calibrateScroll()
                }

                Item { Layout.fillWidth: true }
            }

            Text {
                width: parent.width
                text: Automation.calibrationText
                color: Automation.calibrated ? Theme.muted : Theme.warn
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fontSmall
            }

            Text {
                width: parent.width
                text: "标定只在本次运行有效（不写盘）：框选时屏幕会变成半透明，拖出矩形或用鼠标点一下，按 Esc 取消。"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
            }
        }

        // ---------- 答题数量上限（S10：从设置页搬过来） ----------
        // 它影响的是“这一次跑几题”，跟启动按钮同页更好找。
        // 开关与超能模式联动（`ParamsModel._set_sm_enabled`）：
        // - 开超能 → 自动关掉，题数按各科目的“任务目标 / 已练习”算（未答 + 10%）；
        //   也可以再手动打开，同时打开时以这里的数字为准（core/session.py）
        // - 关超能 → 自动打开并置灰，不能再关
        Card {
            objectName: "quizLimitCard"
            Layout.fillWidth: true
            spacing: 10

            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    text: "答题数量上限"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    font.bold: true
                }

                Item { Layout.fillWidth: true }

                StatusPill {
                    objectName: "quizLimitPill"
                    text: Params.questionLimitEnabled
                          ? "上限 " + Params.questionLimit + " 题"
                          : "按识别结果自动"
                    tone: Params.questionLimitEnabled ? "idle" : "ok"
                }
            }

            ToggleRow {
                id: limitToggle
                objectName: "quizLimitToggle"
                divider: false
                width: parent.width
                text: "限制本次最多答几题"
                // 没开超能模式时这一项必须开着：置灰，不能关；开着超能时反而可以手动打开
                enabled: Params.supermodeEnabled
                description: Params.supermodeEnabled
                             ? "超能模式开着时按各科目的任务目标/已练习自动算；手动打开则以这里的数字为准"
                             : "未启用超能模式：上限固定开着，不能再关"
                onToggled: function (on) { Params.questionLimitEnabled = on }
            }

            SlimSlider {
                id: limitSlider
                objectName: "quizLimitSlider"
                width: parent.width
                label: "最多答题"
                from: 1
                to: 200
                stepSize: 1
                suffix: " 题"
                enabled: Params.questionLimitEnabled
                onMoved: Params.questionLimit = Math.round(value)
            }
        }

        // ---------- 刷题科目（S11 / 简答题 S22） ----------
        // 超能模式按这两行字排队：方括号是顶级科目卡，紧跟的圆括号写该大类里
        // **只要刷**的几个子科目（`[研发陪练](LINUX|JAVA|SQL)`）；不写括号 = 整类
        // 都算；留空 = 不筛选，退回“已练习最少”的老规则。
        // 选择题与简答题各一行：简答题那一行走聊天页的问答流程（`core/essay.py`），
        // 留空 = 不刷简答题。
        Card {
            objectName: "quizSubjectsCard"
            Layout.fillWidth: true
            spacing: 10

            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    text: "刷题科目"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    font.bold: true
                }

                Item { Layout.fillWidth: true }

                StatusPill {
                    objectName: "quizSubjectsPill"
                    text: Params.supermodeSubjects.length > 0 ? "选择题：按清单"
                                                             : "选择题：不筛选"
                    tone: Params.supermodeSubjects.length > 0 ? "ok" : "idle"
                }

                StatusPill {
                    objectName: "quizEssaySubjectsPill"
                    text: Params.supermodeEssaySubjects.length > 0 ? "简答：按清单"
                                                                  : "简答：不刷"
                    tone: Params.supermodeEssaySubjects.length > 0 ? "ok" : "idle"
                }
            }

            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    objectName: "quizSubjectsLabel"
                    text: "选择题"
                    Layout.preferredWidth: 48
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                TextField {
                    id: subjectsField
                    objectName: "quizSubjectsField"
                    Layout.fillWidth: true
                    enabled: !Automation.running

                    color: Theme.text
                    placeholderText: Params.supermodeSubjectsDefault
                    placeholderTextColor: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    selectByMouse: true
                    leftPadding: 8
                    rightPadding: 8
                    background: Rectangle {
                        radius: Theme.radiusSmall
                        color: "transparent"
                        border.width: 1
                        border.color: subjectsField.activeFocus
                                      ? Theme.accent : Theme.fieldBorder
                    }

                    onTextChanged: {
                        if (text !== Params.supermodeSubjects)
                            Params.supermodeSubjects = text;
                    }
                }

                PrimaryButton {
                    objectName: "quizSubjectsDefault"
                    text: "恢复默认"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Params.supermodeSubjects =
                               Params.supermodeSubjectsDefault
                }
            }

            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    objectName: "quizEssaySubjectsLabel"
                    text: "简答题"
                    Layout.preferredWidth: 48
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                TextField {
                    id: essaySubjectsField
                    objectName: "quizEssaySubjectsField"
                    Layout.fillWidth: true
                    enabled: !Automation.running

                    color: Theme.text
                    placeholderText: Params.supermodeEssaySubjectsDefault
                    placeholderTextColor: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    selectByMouse: true
                    leftPadding: 8
                    rightPadding: 8
                    background: Rectangle {
                        radius: Theme.radiusSmall
                        color: "transparent"
                        border.width: 1
                        border.color: essaySubjectsField.activeFocus
                                      ? Theme.accent : Theme.fieldBorder
                    }

                    onTextChanged: {
                        if (text !== Params.supermodeEssaySubjects)
                            Params.supermodeEssaySubjects = text;
                    }
                }

                PrimaryButton {
                    objectName: "quizEssaySubjectsDefault"
                    text: "恢复默认"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Params.supermodeEssaySubjects =
                               Params.supermodeEssaySubjectsDefault
                }
            }

            Text {
                objectName: "quizSubjectsHint"
                width: parent.width
                text: "方括号写顶级科目，紧跟的圆括号写这类里要刷的子科目（竖线/顿号分隔）；不写括号 = 整类都算。选择题留空则不筛选，按已练习最少挑卡；简答题留空 = 不刷简答题（需要「内置浏览器」方式，逐题在聊天页里问答）。"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
            }
        }

        // ---------- 超能模式（S7.5） ----------
        // 段住在 params.supermode：启用开关、进入步骤链、取题通道三项都在这张卡里。
        // 步骤链只收一行字（箭头/斜杠/顿号/换行都认），拆成 steps 由 ParamsModel 做；
        // 删空不会得到空链——normalize_config 会补回默认三步。
        Card {
            objectName: "quizSupermodeCard"
            Layout.fillWidth: true
            spacing: 10

            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    text: "超能模式"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    font.bold: true
                }

                Item { Layout.fillWidth: true }

                StatusPill {
                    objectName: "quizSupermodePill"
                    text: Automation.supermodeText
                    tone: Automation.supermodeEnabled ? "ok" : "idle"
                }
            }

            // 前台包名（S10）：超能模式用"当前前台应用"确认是不是停在答题 App 上，
            // 读不到时可以用下面这一栏手填（写回 params.supermode.package）。
            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    text: "前台包名"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                }

                TextField {
                    id: packageField
                    objectName: "quizSupermodePackage"
                    Layout.fillWidth: true
                    enabled: !Automation.running

                    color: Theme.text
                    placeholderText: "com.jnbank.jnsg"
                    placeholderTextColor: Theme.muted
                    font.family: Theme.monoFamily
                    font.pixelSize: Theme.fontBody
                    selectByMouse: true
                    leftPadding: 8
                    rightPadding: 8
                    background: Rectangle {
                        radius: Theme.radiusSmall
                        color: "transparent"
                        border.width: 1
                        border.color: packageField.activeFocus
                                      ? Theme.accent : Theme.fieldBorder
                    }

                    onTextChanged: {
                        if (text !== Params.supermodePackage)
                            Params.supermodePackage = text;
                    }
                }

                PrimaryButton {
                    objectName: "quizSupermodeDetect"
                    text: "获取当前前台"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Automation.detectPackage()
                }
            }

            Text {
                objectName: "quizSupermodePackageHint"
                width: parent.width
                text: Automation.packageProbeText.length > 0
                      ? Automation.packageProbeText
                      : "点「获取当前前台」从手机读一次包名；也可以手填，留空则用默认值。"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
            }

            ToggleRow {
                id: smToggle
                objectName: "quizSupermodeToggle"
                divider: false
                width: parent.width
                text: "启用超能模式"
                description: "从首页开始按步骤链自己走进答题页，再启动全自动任务"
                enabled: !Automation.running
                onToggled: function (on) { Params.supermodeEnabled = on }
            }

            RowLayout {
                width: parent.width
                spacing: 10

                Text {
                    text: "进入步骤链"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                }

                TextField {
                    id: stepsField
                    objectName: "quizSupermodeSteps"
                    Layout.fillWidth: true
                    // 与启用开关解耦：先填链再启用是常见顺序，只有运行中不许改
                    enabled: !Automation.running

                    color: Theme.text
                    placeholderText: "学习强行 → 信息技术部 → 我的任务"
                    placeholderTextColor: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    selectByMouse: true
                    leftPadding: 8
                    rightPadding: 8
                    background: Rectangle {
                        radius: Theme.radiusSmall
                        color: "transparent"
                        border.width: 1
                        border.color: stepsField.activeFocus
                                      ? Theme.accent : Theme.fieldBorder
                    }

                    onTextChanged: {
                        if (text !== Params.supermodeStepsText)
                            Params.supermodeStepsText = text;
                    }
                }

                PrimaryButton {
                    text: "恢复默认"
                    secondary: true
                    enabled: !Automation.running
                    onClicked: Params.supermodeStepsText = ""
                }
            }

            Text {
                width: parent.width
                text: "共 " + Params.supermodeStepCount
                      + " 步；用 → / 斜杠 / 顿号 / 换行分隔，最多 8 步。"
                color: Theme.muted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
            }

            ToggleRow {
                id: smCdpToggle
                objectName: "quizSupermodeCdp"
                divider: false
                width: parent.width
                text: "用 CDP 直接读题（更快）"
                description: "读 WebView 的 DOM，单题几毫秒；连不上时这一次自动回退 OCR"
                enabled: !Automation.running
                onToggled: function (on) { Params.supermodeUseCdp = on }
            }

            Text {
                objectName: "quizSupermodeHint"
                width: parent.width
                text: Automation.supermodeHint
                color: Automation.supermodeEnabled ? Theme.muted : Theme.warn
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
            }
        }

        // ---------- AI 指令 ----------
        // 高度跟着内容走：本页套在 ScrollView 里（S22），`Layout.fillHeight`
        // 拿不到可分配的余量，两块文本框会各塌成一行；这里按内容撑开，
        // 两个 TextArea 各给固定高度（超过就自己内部滚动）。
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: promptColumn.implicitHeight + Theme.pad * 2
            radius: Theme.radius
            color: Theme.card
            border.width: 1
            border.color: Theme.border

            ColumnLayout {
                id: promptColumn
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: Theme.pad
                spacing: 8

                Text {
                    objectName: "promptLabel"
                    text: "AI 指令（选择题）"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                TextArea {
                    id: promptArea
                    objectName: "promptArea"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 76

                    color: Theme.text
                    selectionColor: Theme.accent
                    selectedTextColor: "#FFFFFF"
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    wrapMode: TextArea.Wrap
                    selectByMouse: true
                    placeholderText: "例如：请给出答案。单选给出一个大写字母选项；多选选项间用逗号隔开："
                    placeholderTextColor: Theme.muted
                    leftPadding: 0
                    topPadding: 0
                    background: Rectangle { color: "transparent" }

                    onTextChanged: {
                        if (text !== Params.prompt)
                            Params.prompt = text;
                    }
                }

                // 简答题指令（S22）：答案要的是一段话，不是字母，所以单独一串
                Text {
                    objectName: "essayPromptLabel"
                    text: "AI 指令（简答题）"
                    color: Theme.muted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSmall
                }

                TextArea {
                    id: essayPromptArea
                    objectName: "essayPromptArea"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 76

                    color: Theme.text
                    selectionColor: Theme.accent
                    selectedTextColor: "#FFFFFF"
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    wrapMode: TextArea.Wrap
                    selectByMouse: true
                    placeholderText: Params.essayPromptDefault
                    placeholderTextColor: Theme.muted
                    leftPadding: 0
                    topPadding: 0
                    background: Rectangle { color: "transparent" }

                    onTextChanged: {
                        if (text !== Params.essayPrompt)
                            Params.essayPrompt = text;
                    }
                }
            }
        }
    }
}
