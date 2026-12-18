# -*- coding: utf-8 -*-
"""QML 四页（V4 S5.4）：渲染载入、模型 ↔ 控件两个方向、主题与懒加载。

`offscreen` 平台插件：不开真窗口。模型用 `ui.app.bind_models()` 建的真身
（不是替身）——页面里每一句 `Params.xxx` / `Logs.xxx` / `Devices.xxx` 都要
有对应属性，用替身反而测不出属性名写错。

设备动作不在这里跑：`Devices.refresh()` 是用户点按钮才触发的，测试只
验证页面把按钮接在了模型的槽上（见 test_device_page_refresh_button）。
"""

import json
import os
import shutil
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QMetaObject, QObject, Qt, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine

    import ui.app as qt_app

    HAVE_QT = True
except ImportError:          # pragma: no cover - 只在没装 PySide6 时走
    HAVE_QT = False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE_CLASSES = {"device": "DevicePage", "quiz": "QuizPage", "log": "LogPage",
                "settings": "SettingsPage"}
# 内页四页走 pageLoader；AI 页（S6b）走独立的 browserLoader，因为它不许
# 被切页销毁（WebEngine 会话与页面同寿），所以不从 open_page 走。


def _rmdir(path):
    for name in os.listdir(path):
        os.remove(os.path.join(path, name))
    os.rmdir(path)


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class FourPagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.tmp = tempfile.mkdtemp()
        cls.params_path = os.path.join(cls.tmp, "params.json")
        shutil.copy(os.path.join(ROOT, "params.json"), cls.params_path)
        cls.warnings = []
        cls.engine = QQmlApplicationEngine()
        cls.engine.warnings.connect(
            lambda errors: cls.warnings.extend(e.toString() for e in errors))
        # threaded=False：设备动作同步执行，测试不等线程
        cls.models = qt_app.bind_models(cls.engine, cls.params_path,
                                        threaded=False, log_dir="")
        cls.engine.load(QUrl.fromLocalFile(
            os.path.join(qt_app._qml_dir(), qt_app.QML_MAIN)))
        roots = cls.engine.rootObjects()
        cls.win = roots[0] if roots else None
        # 首帧快照：后面用例会把四页都点一遍，那时再数「编译过哪几页」就晚了
        cls.first_frame = [obj.metaObject().className()
                           for obj in cls.win.findChildren(QObject)] if cls.win else []

    @classmethod
    def tearDownClass(cls):
        if cls.win is not None:
            cls.win.setVisible(False)
        cls.engine.deleteLater()
        _rmdir(cls.tmp)

    def setUp(self):
        if self.win is None:
            self.fail("Main.qml 未载入")
        self.loader = self.win.findChild(QObject, "pageLoader")
        self.assertIsNotNone(self.loader, "Main.qml 里应有 objectName=pageLoader")

    # ------------------------------------------------------------------
    # 工具
    # ------------------------------------------------------------------
    def open_page(self, key):
        """切到某一页，返回该页的根 Item；顺带断言载入没冒新警告。"""
        before = len(self.warnings)
        self.win.setProperty("currentPage", key)
        self.app.processEvents()
        item = self.loader.property("item")
        self.assertIsNotNone(item, "%s 页未载入" % key)
        self.assertIn(PAGE_CLASSES[key], item.metaObject().className())
        self.assertEqual(self.warnings[before:], [], "载入 %s 时有 QML 警告" % key)
        return item

    @staticmethod
    def children_of(page, kind):
        """按 QML 类型名捞子控件（SlimSlider / ToggleRow / LogPanel / TextArea）。

        不能用 `findChildren(QObject)`：Repeater 孵出来的委托只设了 parentItem，
        QObject 父对象是 None（实测 `row.parent() is None`），走 QObject 树会
        整批漏掉；`childItems()` 才是可视树。
        """
        found = []

        def walk(item):
            if kind in item.metaObject().className():
                found.append(item)
            for child in item.childItems():
                walk(child)

        walk(page)
        return found

    # ------------------------------------------------------------------
    # 载入与懒加载
    # ------------------------------------------------------------------
    def test_window_and_preview_canvas(self):
        self.assertEqual(self.win.title(), "大扫除小助手")
        self.assertIsNotNone(self.win.findChild(QObject, "previewCanvas"),
                             "预览画布跨页常驻，不该被 Loader 带走")

    def test_only_visited_pages_are_compiled(self):
        """Loader 懒加载：首帧只编译设备页，其余页（含 AI 页）要等用户点进去。"""
        self.assertTrue(any("DevicePage" in n for n in self.first_frame), "首帧")
        for key in ("quiz", "log", "settings"):
            self.assertFalse(any(PAGE_CLASSES[key] in n for n in self.first_frame),
                             "%s 不该在首帧就编译" % key)
        self.assertFalse(any("BrowserPage" in n for n in self.first_frame),
                         "AI 页冷载入 4s，不该压在启动路径上")

    def test_each_page_loads(self):
        for key in ("device", "quiz", "log", "settings"):
            self.open_page(key)
        self.assertEqual(self.warnings, [])

    def test_browser_loader_is_lazy(self):
        """AI 页用独立 Loader：首帧 active=false，置位后才编译（这里不置位）。

        不切到 AI 页：那会实例化 `WebEngineView`，而 `QtWebEngineQuick.initialize()`
        必须在 `QGuiApplication` 之前调，测试进程里早就建过 app 了。
        真正的端到端放在子进程里跑（tests/test_browser_page.py）。
        """
        loader = self.win.findChild(QObject, "browserLoader")
        self.assertIsNotNone(loader, "Main.qml 里应有 objectName=browserLoader")
        self.assertFalse(loader.property("active"), "首帧不该编译 AI 页")
        self.assertIsNone(loader.property("item"))
        self.assertEqual(loader.property("source").toString(),
                         "pages/BrowserPage.qml")
        self.assertFalse(self.win.property("browserOpened"))

        # 导航上有一项，且页名映射到那个文件
        labels = [item["key"] for item in
                  self.win.property("navItems").toVariant()]
        self.assertIn("browser", labels)
        sources = self.win.property("pageSources").toVariant()
        self.assertEqual(sources["browser"], "pages/BrowserPage.qml")

    def test_page_files_exist(self):
        pages = os.path.join(qt_app._qml_dir(), "pages")
        found = sorted(n for n in os.listdir(pages) if n.endswith(".qml"))
        self.assertEqual(found, ["BrowserPage.qml", "DevicePage.qml",
                                 "LogPage.qml", "QuizPage.qml",
                                 "SettingsPage.qml"])

    # ------------------------------------------------------------------
    # 设置页：模型 → 控件 / 控件 → 模型
    # ------------------------------------------------------------------
    def test_settings_sliders_follow_params(self):
        page = self.open_page("settings")
        sliders = self.children_of(page, "SlimSlider")
        # S10：答题数量上限搬到答题页了，设置页只剩四个延时 + 掉线等待
        self.assertEqual(len(sliders), 5, "设置页应有 5 个延时/重连滑条")
        params = self.models.params
        expected = [params.aiWait, params.clickResponse, params.step,
                    params.scrollSettle, params.reconnectTimeout]
        self.assertEqual([round(s.property("value")) for s in sliders], expected)

        # 外部改值（手改 params.json 后 reload）→ 800ms 防抖不参与显示，立刻就变
        params.scrollSettle = 4321
        self.app.processEvents()
        self.assertEqual(round(sliders[3].property("value")), 4321)

    def test_delay_switch_gates_the_sliders(self):
        """S10：开关写“按下面的参数固定等待”——开着滑条才生效，关着由程序自动判。"""
        page = self.open_page("settings")
        toggle = page.findChild(QObject, "settingsDelayFixed")
        self.assertIsNotNone(toggle, "设置页缺 objectName=settingsDelayFixed")
        sliders = self.children_of(page, "SlimSlider")
        # 前四个是延时，最后一个是断线自愈的“掉线后最多等待”（它永远可用）
        delay_sliders = sliders[:4]
        params = self.models.params

        params.delayAuto = False                     # 固定等待
        self.app.processEvents()
        self.assertTrue(toggle.property("checked"))
        self.assertTrue(all(s.property("enabled") for s in delay_sliders))

        toggle.setProperty("checked", False)         # 用户点一下（关）
        toggle.toggled.emit(False)
        self.assertTrue(params.delayAuto, "关掉开关 = 交回程序自动判定")
        self.app.processEvents()
        self.assertFalse(any(s.property("enabled") for s in delay_sliders),
                         "自动判定时四条滑条不生效，要置灰")

    def test_reconnect_slider_writes_back_to_params(self):
        """S8：设置页那条“掉线后最多等待”要能落到 params.json。"""
        page = self.open_page("settings")
        params = self.models.params
        slider = [s for s in self.children_of(page, "SlimSlider")
                  if s.property("label") == "掉线后最多等待"]
        self.assertEqual(1, len(slider))
        slider[0].setProperty("value", 25)
        # 程序改 value 不会有 Slider.moved（那是拖动才发的），这里照拖动发一次
        slider[0].moved.emit(25)
        self.app.processEvents()
        self.assertEqual(25, params.reconnectTimeout)
        params.flush()
        with open(self.params_path, encoding="utf-8") as f:
            self.assertEqual(25, json.load(f)["reconnect_timeout_min"])

    def test_settings_toggles_follow_params(self):
        page = self.open_page("settings")
        toggles = self.children_of(page, "ToggleRow")
        self.assertEqual(len(toggles), 7)
        params = self.models.params
        # 按文字取而不是按顺序取：卡片增删（S6b-2 加了「AI 答案来源」）不该
        # 把断言连带改位置
        by_text = {t.property("text"): t for t in toggles}
        expected = {
            "保存题目与答案（md + xlsx）": params.saveRecords,
            "保存每题判分截图": params.saveResultScreens,
            "保存每题题目截图（排错用）": params.saveQuestionScreens,
            "自动滚动到页末": params.autoScroll,
            "窗口置顶": params.topmost,
            "运行期间隐藏内置浏览器": params.browserHidden,
            # S10：开关是“按参数固定等待”，与 `delayAuto`（True = 自动）反向
            "按下面的参数固定等待": not params.delayAuto,
        }
        self.assertEqual(sorted(by_text), sorted(expected))
        for text, checked in expected.items():
            self.assertEqual(by_text[text].property("checked"), checked, text)

        topmost = by_text["窗口置顶"]
        params.topmost = True
        self.app.processEvents()
        self.assertTrue(topmost.property("checked"))
        params.topmost = False
        self.app.processEvents()
        self.assertFalse(topmost.property("checked"))

    def test_settings_theme_writes_params_and_switches(self):
        """设置页改主题：Params.themeKey → Main.qml → Theme.current（并落盘）。"""
        self.open_page("settings")
        self.addCleanup(self.models.params.reload)
        self.models.params.themeKey = "taupe"
        self.app.processEvents()
        self.assertEqual(self.win.property("themeKey"), "taupe")
        self.assertEqual(self.win.property("themeName"), "暖驼棕")

        self.models.params.flush()
        with open(self.params_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["ui_theme"], "taupe")

    # ------------------------------------------------------------------
    # 设备页：勾选项与参数同源
    # ------------------------------------------------------------------
    def test_device_page_scrcpy_toggles(self):
        page = self.open_page("device")
        toggles = self.children_of(page, "ToggleRow")
        self.assertEqual(len(toggles), 6, "6 个 scrcpy 选项各一行")
        picked = self.models.params.scrcpyOptions
        self.assertEqual([t.property("checked") for t in toggles],
                         [t.property("optionKey") in picked for t in toggles])

        self.addCleanup(self.models.params.setScrcpyOption, "low_brightness",
                        False)
        self.models.params.setScrcpyOption("low_brightness", True)
        self.app.processEvents()
        rows = [t for t in toggles if t.property("optionKey") == "low_brightness"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0].property("checked"))

    def test_device_page_refresh_button_calls_model(self):
        """按钮接的是模型的槽：点一下设备列表就填上来（替身 adb 无副作用）。"""
        from tests.fakes import FakeAdb

        page = self.open_page("device")
        adb = FakeAdb()
        self.models.devices._adb_instance = adb
        self.addCleanup(self._forget_adb)

        buttons = self.children_of(page, "PrimaryButton")
        refresh = [b for b in buttons if b.property("text") == "刷新设备"]
        self.assertEqual(len(refresh), 1)
        QMetaObject.invokeMethod(refresh[0], "clicked")
        self.app.processEvents()

        self.assertEqual(len(self.models.devices.devices), 1)
        self.assertEqual(len(self.children_of(page, "StatusPill")), 1)
        self.assertEqual(self.models.devices.status, "发现 1 台设备")

    def _forget_adb(self):
        self.models.devices._adb_instance = None
        self.models.devices.refresh()      # 让状态回到"未刷新"之外的无害值

    # ------------------------------------------------------------------
    # 答题页：prompt 双向
    # ------------------------------------------------------------------
    def test_quiz_prompt_two_way(self):
        page = self.open_page("quiz")
        area = page.findChild(QObject, "promptArea")
        self.assertIsNotNone(area, "QuizPage 应有 objectName=promptArea（选择题指令）")
        self.assertEqual(area.property("text"), self.models.params.prompt)

        # 控件 → 模型（QML 的 onTextChanged 写回）
        area.setProperty("text", "只回字母")
        self.app.processEvents()
        self.assertEqual(self.models.params.prompt, "只回字母")

        # 模型 → 控件（promptChanged → pull）
        self.addCleanup(self.models.params.reload)
        self.models.params.prompt = "只回数字"
        self.app.processEvents()
        self.assertEqual(area.property("text"), "只回数字")

    def test_quiz_essay_prompt_two_way(self):
        """S22：简答题指令单独一栏，与选择题那栏各写各的。"""
        page = self.open_page("quiz")
        area = page.findChild(QObject, "essayPromptArea")
        self.assertIsNotNone(area,
                             "QuizPage 应有 objectName=essayPromptArea（简答题指令）")
        params = self.models.params
        before = params.essayPrompt
        self.addCleanup(setattr, params, "essayPrompt", before)
        self.assertEqual(area.property("text"), params.essayPrompt)

        # 控件 → 模型：只动简答那一串，选择题那串不受影响
        choice_before = params.prompt
        area.setProperty("text", "这是简答题，50 字内作答")
        self.app.processEvents()
        self.assertEqual(params.essayPrompt, "这是简答题，50 字内作答")
        self.assertEqual(params.prompt, choice_before)

        # 模型 → 控件（essayPromptChanged → pull）
        params.essayPrompt = "这是简答题，40 字内作答"
        self.app.processEvents()
        self.assertEqual(area.property("text"), "这是简答题，40 字内作答")

    def test_quiz_subjects_field_two_way(self):
        """S11：刷题清单文本框 —— 默认值回填、敲键写回、模型改动再回填。"""
        page = self.open_page("quiz")
        field = page.findChild(QObject, "quizSubjectsField")
        self.assertIsNotNone(field, "QuizPage 应有 objectName=quizSubjectsField")
        self.assertIsNotNone(page.findChild(QObject, "quizSubjectsDefault"),
                             "应有一颗「恢复默认」按钮")
        params = self.models.params
        self.addCleanup(setattr, params, "supermodeSubjects",
                        params.supermodeSubjectsDefault)
        self.assertEqual(field.property("text"), params.supermodeSubjects)

        # 控件 → 模型（QML 的 onTextChanged 写回）
        field.setProperty("text", "[科技法规]")
        self.app.processEvents()
        self.assertEqual(params.supermodeSubjects, "[科技法规]")

        # 模型 → 控件（supermodeChanged → pullSupermode）
        params.supermodeSubjects = params.supermodeSubjectsDefault
        self.app.processEvents()
        self.assertEqual(field.property("text"),
                         params.supermodeSubjectsDefault)

    def test_quiz_essay_subjects_field_two_way(self):
        """S22：「刷题科目」分成两行——简答那一行同样双向绑定。"""
        page = self.open_page("quiz")
        field = page.findChild(QObject, "quizEssaySubjectsField")
        self.assertIsNotNone(field,
                             "QuizPage 应有 objectName=quizEssaySubjectsField")
        self.assertIsNotNone(page.findChild(QObject, "quizEssaySubjectsDefault"),
                             "简答那一行也要有一颗「恢复默认」")
        params = self.models.params
        self.addCleanup(setattr, params, "supermodeEssaySubjects",
                        params.supermodeEssaySubjectsDefault)
        self.assertEqual(field.property("text"), params.supermodeEssaySubjects)

        field.setProperty("text", "[风险传导]")
        self.app.processEvents()
        self.assertEqual(params.supermodeEssaySubjects, "[风险传导]")
        self.assertEqual(params.supermodeSubjects,
                         params.supermodeSubjectsDefault,
                         "改简答那一行不该动到选择题那一行")

        params.supermodeEssaySubjects = params.supermodeEssaySubjectsDefault
        self.app.processEvents()
        self.assertEqual(field.property("text"),
                         params.supermodeEssaySubjectsDefault)

    def test_quiz_run_buttons_are_wired(self):
        """S5.5：启动 / 停止 / 一键标定 / 四个单点按钮全部接在 Automation 上。"""
        self.set_ai_mode("window")          # 标定按钮只属于外部窗口那条
        page = self.open_page("quiz")
        buttons = {b.property("text"): b
                   for b in self.children_of(page, "PrimaryButton")}
        for label in ("启动全自动任务", "紧急停止 (Esc)", "一键标定",
                      "AI 页面区", "输入框", "发送键", "滚动位置"):
            self.assertIn(label, buttons)
        # 启动随时可点（缺什么由 Automation.start() 记日志）；停止只在运行中可点
        self.assertTrue(buttons["启动全自动任务"].property("enabled"))
        self.assertFalse(buttons["紧急停止 (Esc)"].property("enabled"))

    def set_ai_mode(self, mode):
        """切答案来源；用完还原（params.json 默认是 browser）。"""
        params = self.models.params
        previous = params.aiMode
        params.aiMode = mode
        self.app.processEvents()
        self.addCleanup(setattr, params, "aiMode", previous)

    def test_quiz_cards_follow_ai_mode(self):
        """browser 模式看浏览器卡，window 模式才出现标定卡（两张不同时在屏上）。"""
        page = self.open_page("quiz")
        browser_card = page.findChild(QObject, "quizBrowserCard")
        calib_card = page.findChild(QObject, "quizCalibrationCard")
        self.assertIsNotNone(browser_card, "QuizPage 应有 objectName=quizBrowserCard")
        self.assertIsNotNone(calib_card, "QuizPage 应有 objectName=quizCalibrationCard")

        self.set_ai_mode("browser")
        self.assertTrue(browser_card.property("visible"))
        self.assertFalse(calib_card.property("visible"))

        self.models.params.aiMode = "window"
        self.app.processEvents()
        self.assertFalse(browser_card.property("visible"))
        self.assertTrue(calib_card.property("visible"))

    def test_quiz_start_without_device_logs_hint(self):
        """点“启动”走 Automation.start()：没有设备就把原因写进日志。"""
        page = self.open_page("quiz")
        self.models.logs.clear()
        self.addCleanup(self.models.logs.clear)
        buttons = {b.property("text"): b
                   for b in self.children_of(page, "PrimaryButton")}
        QMetaObject.invokeMethod(buttons["启动全自动任务"], "clicked")
        self.app.processEvents()
        self.assertIn("请先连接 adb 设备", self.models.logs.dump())

    def test_quiz_calibration_text_follows_model(self):
        """标定状态文字与 `Automation.calibrationText` 同一个来源。"""
        self.set_ai_mode("window")
        page = self.open_page("quiz")
        texts = [item.property("text")
                 for item in self.children_of(page, "Text")]
        self.assertIn(self.models.automation.calibrationText, texts)

    # ------------------------------------------------------------------
    # 答题页：超能模式卡（S7.5）
    # ------------------------------------------------------------------
    def test_quiz_supermode_card_follows_params(self):
        page = self.open_page("quiz")
        card = page.findChild(QObject, "quizSupermodeCard")
        self.assertIsNotNone(card, "QuizPage 应有 objectName=quizSupermodeCard")
        toggle = page.findChild(QObject, "quizSupermodeToggle")
        cdp = page.findChild(QObject, "quizSupermodeCdp")
        steps = page.findChild(QObject, "quizSupermodeSteps")
        hint = page.findChild(QObject, "quizSupermodeHint")
        for name, item in (("quizSupermodeToggle", toggle),
                           ("quizSupermodeCdp", cdp),
                           ("quizSupermodeSteps", steps),
                           ("quizSupermodeHint", hint)):
            self.assertIsNotNone(item, "QuizPage 缺 objectName=%s" % name)

        params = self.models.params
        self.assertEqual(toggle.property("checked"), params.supermodeEnabled)
        self.assertEqual(cdp.property("checked"), params.supermodeUseCdp)
        self.assertEqual(steps.property("text"), params.supermodeStepsText)
        self.assertEqual(hint.property("text"),
                         self.models.automation.supermodeHint)
        self.assertIn("选择题", hint.property("text"), "启用与否都要提示只支持选择题")

        # 模型 → 控件（supermodeChanged → pullSupermode）
        self.addCleanup(params.reload)
        params.supermodeEnabled = True
        params.supermodeStepsText = "首页 → 我的任务"
        self.app.processEvents()
        self.assertTrue(toggle.property("checked"))
        self.assertEqual(steps.property("text"), "首页 → 我的任务")
        self.assertTrue(self.models.automation.supermodeEnabled)
        self.assertIn("首页", hint.property("text"))
        self.assertEqual(self.models.automation.supermodeText[:3], "已启用")

    def test_quiz_supermode_steps_writes_params(self):
        """控件 → 模型：步骤链只收一行字，分隔符由 core.supermode 拆。

        控件没有焦点（测试里拿不到输入焦点），所以写完立刻按模型回填成规范
        写法——「/」「、」都折成「→」。真机上正在敲的时候 `activeFocus` 为
        真，`pullSupermode` 会跳过回填，光标不被顶走。
        """
        page = self.open_page("quiz")
        steps = page.findChild(QObject, "quizSupermodeSteps")
        self.assertIsNotNone(steps)
        self.addCleanup(self.models.params.reload)
        steps.setProperty("text", "首页/学习强行、我的任务")
        self.app.processEvents()
        self.assertEqual(self.models.params.supermodeSteps,
                         ["首页", "学习强行", "我的任务"])
        self.assertEqual(self.models.params.supermodeStepCount, 3)
        self.assertEqual(steps.property("text"), "首页 → 学习强行 → 我的任务")

    # ------------------------------------------------------------------
    # 答题页：上限卡与前台包名（S10）
    # ------------------------------------------------------------------
    def test_quiz_limit_card_follows_params(self):
        """上限卡夹在内置浏览器与超能模式之间，开关与滑条都跟 Params 同源。"""
        page = self.open_page("quiz")
        card = page.findChild(QObject, "quizLimitCard")
        toggle = page.findChild(QObject, "quizLimitToggle")
        slider = page.findChild(QObject, "quizLimitSlider")
        pill = page.findChild(QObject, "quizLimitPill")
        for name, item in (("quizLimitCard", card), ("quizLimitToggle", toggle),
                           ("quizLimitSlider", slider),
                           ("quizLimitPill", pill)):
            self.assertIsNotNone(item, "QuizPage 缺 objectName=%s" % name)

        params = self.models.params
        self.assertEqual(toggle.property("checked"), params.questionLimitEnabled)
        self.assertEqual(round(slider.property("value")), params.questionLimit)

        # 控件 → 模型
        self.addCleanup(params.reload)
        slider.moved.emit(42)
        self.app.processEvents()
        self.assertEqual(42, params.questionLimit)

    def test_quiz_limit_toggle_tracks_supermode(self):
        """开超能 → 上限自动关且可手动再开；关超能 → 自动打开并置灰。"""
        page = self.open_page("quiz")
        toggle = page.findChild(QObject, "quizLimitToggle")
        params = self.models.params
        self.addCleanup(params.reload)

        params.supermodeEnabled = True
        self.app.processEvents()
        self.assertFalse(toggle.property("checked"))
        self.assertTrue(toggle.property("enabled"), "超能开着时仍可手动打开上限")

        params.supermodeEnabled = False
        self.app.processEvents()
        self.assertTrue(toggle.property("checked"))
        self.assertFalse(toggle.property("enabled"), "关掉超能后上限必须开着")

    def test_quiz_package_row_shows_and_writes(self):
        page = self.open_page("quiz")
        field = page.findChild(QObject, "quizSupermodePackage")
        button = page.findChild(QObject, "quizSupermodeDetect")
        self.assertIsNotNone(field, "QuizPage 缺 objectName=quizSupermodePackage")
        self.assertIsNotNone(button, "QuizPage 缺 objectName=quizSupermodeDetect")
        params = self.models.params
        self.assertEqual(field.property("text"), params.supermodePackage)

        # 控件 → 模型（手填包名）
        self.addCleanup(params.reload)
        field.setProperty("text", "cn.custom.app")
        self.app.processEvents()
        self.assertEqual("cn.custom.app", params.supermodePackage)

    # ------------------------------------------------------------------
    # 日志页：模型是真相
    # ------------------------------------------------------------------
    def test_log_page_replays_and_follows(self):
        self.models.logs.clear()
        self.addCleanup(self.models.logs.clear)
        self.models.logs.append("第一行")
        self.models.logs.append("第二行")

        page = self.open_page("log")
        panels = self.children_of(page, "LogPanel")
        self.assertEqual(len(panels), 1)
        self.assertEqual(panels[0].property("count"), 2)
        self.assertEqual(panels[0].property("count"), self.models.logs.count)

        self.models.logs.append("第三行")
        self.app.processEvents()
        self.assertEqual(panels[0].property("count"), 3)

        self.models.logs.clear()
        self.app.processEvents()
        self.assertEqual(panels[0].property("count"), 0)


if __name__ == "__main__":
    unittest.main()
