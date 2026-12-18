# -*- coding: utf-8 -*-
"""Qt 侧的三个模型（V4 S5.4）：ParamsModel / LogModel / DeviceModel。

模型是"真相住在 Python"这句设计的落点：QML 四页会被 Loader 销毁重建，
控件里的值留不住，所以参数、日志、设备状态都在这三个 QObject 里。
本文件只测模型本身，QML 四页在 tests/test_qt_pages.py。

`offscreen` 平台插件：QTimer 要有事件循环，本文件照样建 QGuiApplication
（不是 QCoreApplication——两个测试模块共用一个进程，先建了 QCoreApplication
后面 test_qt_shell 的 QGuiApplication 会直接 abort）。
"""

import json
import os
import shutil
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest

    from adb_service import AdbError
    from app_state import PARAMS_SAVE_DEBOUNCE_MS
    from config import (DEFAULT_ESSAY_PROMPT, DEFAULT_QUESTION_LIMIT,
                        DEFAULT_SCRCPY_OPTIONS, SCRCPY_OPTIONS)
    from tests.fakes import FakeAdb
    from ui import params_model, theme
    from ui.device_model import DeviceModel
    from ui.log_model import MAX_LINES, LogModel, run_log_path

    HAVE_QT = True
except ImportError:          # pragma: no cover - 只在没装 PySide6 时走
    HAVE_QT = False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _rmdir(path):
    for name in os.listdir(path):
        os.remove(os.path.join(path, name))
    os.rmdir(path)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class ModelTestCase(unittest.TestCase):
    """公用：一个临时目录 + params.json 副本 + 全局 QGuiApplication。"""

    BASELINE = {
        "prompt": "请给出答案。",
        "delay_ai_wait_ms": 15000,
        "delay_click_response_ms": 2000,
        "delay_step_ms": 300,
        "delay_scroll_settle_ms": 2000,
        "question_limit": 10,
        "save_session_records": True,
        "save_result_screens": False,
        "save_question_screens": False,
        "auto_scroll_bottom": True,
        "ui_theme": "ink",
        "window_topmost": True,
        # 下面两个是"手调键"：模型不许动
        "ocr_engine": "rapid",
        "ui_window": {"x": 1, "y": 2, "w": 1180, "h": 800},
        "scrcpy_options": ["stay_awake", "high_fps"],
    }

    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(_rmdir, self.tmp)
        self.path = os.path.join(self.tmp, "params.json")
        self.write(self.BASELINE)

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)

    def make(self, **kwargs):
        kwargs.setdefault("interval", 60)     # 默认 800ms 太长，测试里缩到 60
        model = params_model.ParamsModel(self.path, **kwargs)
        self.addCleanup(model.deleteLater)
        return model


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class ParamsModelTest(ModelTestCase):
    def test_loads_file_values(self):
        model = self.make()
        self.assertEqual(model.aiWait, 15000)
        self.assertEqual(model.step, 300)
        self.assertEqual(model.questionLimit, 10)
        self.assertTrue(model.saveRecords)
        self.assertFalse(model.saveResultScreens)
        self.assertEqual(model.prompt, "请给出答案。")
        self.assertEqual(model.themeKey, "ink")
        self.assertEqual(model.scrcpyOptions, ["stay_awake", "high_fps"])

    def test_missing_keys_fall_back_to_defaults(self):
        self.write({"prompt": "只写了 prompt"})
        model = self.make()
        self.assertEqual(model.questionLimit, DEFAULT_QUESTION_LIMIT)
        self.assertEqual(model.scrcpyOptions, list(DEFAULT_SCRCPY_OPTIONS))
        self.assertEqual(model.themeKey, theme.DEFAULT_THEME)
        self.assertEqual(model.aiMode, "browser", "缺键时默认用内置浏览器")
        self.assertTrue(model.browserHidden)

    def test_ai_mode_round_trip(self):
        self.write(dict(self.BASELINE, ai_mode="window"))
        model = self.make()
        self.assertEqual(model.aiMode, "window")
        model.aiMode = "browser"
        model.flush()
        self.assertEqual(_read(self.path)["ai_mode"], "browser")

    def test_unknown_ai_mode_is_not_written_back(self):
        """认不出的模式只影响显示，不把人的手改抹成默认值。"""
        self.write(dict(self.BASELINE, ai_mode="nope"))
        model = self.make()
        self.assertEqual(model.aiMode, "browser")
        self.assertNotIn("ai_mode", model.updates())
        model.flush()
        self.assertEqual(_read(self.path)["ai_mode"], "nope")
        model.aiMode = "also-nope"        # 设置认不出的值也不改（不主动覆写）
        self.assertEqual(model.aiMode, "browser")

    def test_browser_hidden_toggle_round_trip(self):
        self.write(dict(self.BASELINE, browser_hidden_during_run=False))
        model = self.make()
        self.assertFalse(model.browserHidden)
        model.browserHidden = True
        model.flush()
        self.assertTrue(_read(self.path)["browser_hidden_during_run"])

    def test_bad_value_is_not_written_back(self):
        """认不出的值只影响显示，写回时跳过——手改的 abc 不该被抹成默认值。"""
        self.write(dict(self.BASELINE, question_limit="abc"))
        model = self.make()
        self.assertEqual(model.questionLimit, DEFAULT_QUESTION_LIMIT)
        self.assertNotIn("question_limit", model.updates())
        model.flush()
        self.assertEqual(_read(self.path)["question_limit"], "abc")

    def test_out_of_range_kept_on_disk(self):
        """越界值（999）不夹、不回写：载入原样记着，落盘还是 999。"""
        self.write(dict(self.BASELINE, question_limit=999))
        model = self.make()
        self.assertEqual(model.questionLimit, 999)
        model.flush()
        self.assertEqual(_read(self.path)["question_limit"], 999)

    def test_setter_clamps(self):
        model = self.make()
        model.aiWait = 999999
        self.assertEqual(model.aiWait, 60000)
        model.step = 1
        self.assertEqual(model.step, 50)

    def test_debounce_writes_once(self):
        """连改三次只落盘一次（单发 QTimer 重启），且默认防抖就是 800ms。"""
        self.assertEqual(PARAMS_SAVE_DEBOUNCE_MS, 800)
        default = params_model.ParamsModel(self.path)
        self.addCleanup(default.deleteLater)
        self.assertEqual(default._timer.interval(), PARAMS_SAVE_DEBOUNCE_MS)

        model = self.make()
        saved = []
        model.saved.connect(lambda: saved.append(1))
        model.step = 400
        model.step = 500
        model.step = 600
        self.assertEqual(_read(self.path)["delay_step_ms"], 300)   # 还没落盘
        QTest.qWait(200)
        self.assertEqual(saved, [1])
        self.assertEqual(_read(self.path)["delay_step_ms"], 600)

    def test_flush_keeps_unmanaged_keys(self):
        model = self.make()
        model.step = 700
        model.flush()
        data = _read(self.path)
        self.assertEqual(data["delay_step_ms"], 700)
        self.assertEqual(data["ocr_engine"], "rapid")
        self.assertEqual(data["ui_window"], self.BASELINE["ui_window"])

    def test_theme_and_scrcpy_write_back(self):
        model = self.make()
        model.themeKey = "light"
        model.setScrcpyOption("low_brightness", True)
        model.setScrcpyOption("stay_awake", False)
        model.flush()
        data = _read(self.path)
        self.assertEqual(data["ui_theme"], "light")
        # 顺序按 config.SCRCPY_OPTIONS，与勾选先后无关
        self.assertEqual(data["scrcpy_options"], ["low_brightness", "high_fps"])

    def test_unknown_theme_and_option_fall_back(self):
        self.write(dict(self.BASELINE, ui_theme="bogus",
                        scrcpy_options=["nope", "high_fps"]))
        model = self.make()
        self.assertEqual(model.themeKey, theme.DEFAULT_THEME)
        self.assertEqual(model.scrcpyOptions, ["high_fps"])
        model.setScrcpyOption("nope", True)      # 不认识的键不该进模型
        self.assertEqual(model.scrcpyOptions, ["high_fps"])

    def test_scrcpy_flags_translate(self):
        model = self.make()
        flags, steps, labels = model.scrcpyFlags()
        self.assertEqual(flags, ("--stay-awake", "--max-fps", "60"))
        self.assertEqual([desc for desc, _args in steps],
                         ["保持屏幕常亮(USB 连接期间不自动锁屏)"])
        self.assertEqual(labels, ["禁用锁屏", "高帧率 60fps"])
        self.assertEqual(len(model.scrcpyChoices), len(SCRCPY_OPTIONS))

    def test_reload_picks_up_hand_edits(self):
        model = self.make()
        self.write(dict(self.BASELINE, delay_step_ms=1234, prompt="改过了"))
        model.reload()
        self.assertEqual(model.step, 1234)
        self.assertEqual(model.prompt, "改过了")

    # ------------------------------------------------------------------
    # 超能模式段（S7.5）
    # ------------------------------------------------------------------
    def test_supermode_defaults_when_section_is_missing(self):
        model = self.make()
        # S10：默认就开着超能模式、走 CDP、包名用默认那个
        self.assertTrue(model.supermodeEnabled)
        self.assertEqual(model.supermodeSteps,
                         ["学习强行", "信息技术部", "我的任务"])
        self.assertEqual(model.supermodeStepCount, 3)
        self.assertEqual(model.supermodeStepsText,
                         "学习强行 → 信息技术部 → 我的任务")
        self.assertTrue(model.supermodeUseCdp)
        self.assertEqual(model.supermodeSource, "cdp")
        # 段会随第一次落盘补进文件（手写的 params.json 里可能没有它）
        self.assertIn("supermode", model.updates())

    def test_supermode_loads_and_keeps_unmanaged_keys(self):
        """`expand_depth` / `max_refresh` 是 S7.6 的键，模型不许抹掉。"""
        section = {"enabled": True, "app_name": "老文件里的名字",
                   "package": "cn.jn", "data_source": "cdp",
                   "steps": [{"find": "A"}, {"find": "B"}],
                   "expand_depth": 2, "max_refresh": 3}
        self.write(dict(self.BASELINE, supermode=section))
        model = self.make()
        self.assertTrue(model.supermodeEnabled)
        self.assertEqual(model.supermodeSteps, ["A", "B"])
        self.assertTrue(model.supermodeUseCdp)
        model.step = 400                      # 借一个已有改动逼出落盘
        model.flush()
        data = _read(self.path)["supermode"]
        self.assertEqual(data["expand_depth"], 2)
        self.assertEqual(data["max_refresh"], 3)
        self.assertEqual(data["package"], "cn.jn")
        # S13：老键随落盘一起清掉，日志不会再念它
        self.assertNotIn("app_name", data)

    def test_supermode_edits_round_trip(self):
        model = self.make()
        model.supermodeEnabled = True
        model.supermodeStepsText = "首页/学习强行、我的任务"
        model.supermodeUseCdp = True
        model.flush()
        data = _read(self.path)["supermode"]
        self.assertTrue(data["enabled"])
        self.assertEqual([step["find"] for step in data["steps"]],
                         ["首页", "学习强行", "我的任务"])
        self.assertEqual(data["data_source"], "cdp")

    def test_supermode_blank_steps_keep_default(self):
        model = self.make()
        model.supermodeStepsText = "   "
        self.assertEqual(model.supermodeSteps,
                         ["学习强行", "信息技术部", "我的任务"])

    def test_subject_list_defaults_and_round_trips(self):
        """S11：刷题清单缺省填用户给的那一串，手写的空串照原样存（= 不筛选）。"""
        model = self.make()
        self.assertEqual(model.supermodeSubjects,
                         "[重点业务][科技法规][研发陪练](LINUX|JAVA|SQL)")
        self.assertEqual(model.supermodeSubjects,
                         model.supermodeSubjectsDefault)

        model.supermodeSubjects = "[科技法规]"
        self.assertEqual(model.supermodeSubjects, "[科技法规]")
        model.flush()
        self.assertEqual(_read(self.path)["supermode"]["subjects"],
                         "[科技法规]")

        model.supermodeSubjects = ""
        model.flush()
        self.assertEqual(_read(self.path)["supermode"]["subjects"], "",
                         "空串 = 不筛选，不能被归一化改回默认")

    def test_essay_subject_list_defaults_and_round_trips(self):
        """S22：简答题清单缺省只有 `[风险传导]`，空串照原样存（= 不刷简答）。"""
        model = self.make()
        self.assertEqual("[风险传导]", model.supermodeEssaySubjects)
        self.assertEqual(model.supermodeEssaySubjectsDefault,
                         model.supermodeEssaySubjects)

        model.supermodeEssaySubjects = "[风险传导][案例分析]"
        model.flush()
        self.assertEqual("[风险传导][案例分析]",
                         _read(self.path)["supermode"]["essay_subjects"])

        model.supermodeEssaySubjects = ""
        model.flush()
        self.assertEqual("", _read(self.path)["supermode"]["essay_subjects"],
                         "空串 = 不刷简答题，不能被归一化改回默认")

    def test_essay_prompt_is_a_separate_key(self):
        model = self.make()
        self.assertEqual("", model.essayPrompt,
                         "文件里没写就是空串，由答案来源退回 config 默认")
        self.assertEqual(DEFAULT_ESSAY_PROMPT, model.essayPromptDefault)

        model.essayPrompt = "这是简答题，50 字内作答"
        model.flush()
        data = _read(self.path)
        self.assertEqual("这是简答题，50 字内作答", data["essay_prompt"])
        self.assertEqual("请给出答案。", data["prompt"], "两串指令各存各的")

    def test_supermode_signal_fires_once_per_real_change(self):
        model = self.make()
        seen = []
        model.supermodeChanged.connect(lambda: seen.append(1))
        model.supermodeEnabled = False         # 默认是开着的，先关掉
        model.supermodeEnabled = False         # 等值不重复发
        model.supermodeUseCdp = False
        self.assertEqual(len(seen), 2)

    def test_supermode_config_is_a_read_only_copy(self):
        """S7.6 起启动时要拿整段做快照：给的是副本，改它不能碰到模型。"""
        model = self.make()
        model.supermodeStepsText = "首页 → 我的任务"
        segment = model.supermode_config()
        self.assertEqual([{"find": "首页"}, {"find": "我的任务"}],
                         segment["steps"])
        segment["enabled"] = False             # 改副本
        segment["steps"].append({"find": "别处"})
        self.assertTrue(model.supermodeEnabled)
        self.assertEqual(["首页", "我的任务"], model.supermodeSteps)

    def test_bad_supermode_section_is_not_written_back(self):
        """段写成一句话（不是对象）只影响显示，落盘时跳过该键。

        S10 起缺省即“开着”，所以这一段读到的是默认配置（enabled=True、
        包名走默认），但文件里那句 `"oops"` 一个字节都不动。
        """
        self.write(dict(self.BASELINE, supermode="oops"))
        model = self.make()
        self.assertTrue(model.supermodeEnabled)
        self.assertNotIn("supermode", model.updates())
        model.flush()
        self.assertEqual(_read(self.path)["supermode"], "oops")

    def test_supermode_switch_drives_the_question_limit(self):
        """S10（按用户口径）：开超能 → 上限自动关；关超能 → 自动打开且不能再关。"""
        model = self.make()
        # 段缺失时缺省即“开着”，上限跟着推成“关”（题数按识别结果算）
        self.assertTrue(model.supermodeEnabled)
        self.assertFalse(model.questionLimitEnabled)

        model.supermodeEnabled = False
        self.assertTrue(model.questionLimitEnabled)
        model.questionLimitEnabled = False      # 界面置灰，模型层也不许关
        model.supermodeEnabled = True
        self.assertFalse(model.questionLimitEnabled)

    def test_question_limit_switch_is_kept_from_the_file(self):
        """文件里写死的那一项照文件走——手动打开上限是允许的。"""
        self.write(dict(self.BASELINE, question_limit_enabled=True))
        model = self.make()
        self.assertTrue(model.supermodeEnabled)
        self.assertTrue(model.questionLimitEnabled)

    def test_delay_auto_defaults_on_and_round_trips(self):
        model = self.make()
        self.assertTrue(model.delayAuto, "缺键时默认开着（吃程序的自动判定）")
        model.delayAuto = False
        model.flush()
        self.assertFalse(_read(self.path)["delay_auto"])

    def test_package_defaults_to_the_quiz_app(self):
        model = self.make()
        self.assertEqual(model.supermodePackage, "com.jnbank.jnsg")
        model.supermodePackage = "  "
        self.assertEqual(model.supermodePackage, "com.jnbank.jnsg",
                         "删空回默认值，不落一个空包名")


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class LogModelTest(ModelTestCase):
    def test_append_trim_and_clear(self):
        model = LogModel(max_lines=3)
        hints = []
        model.appended.connect(hints.append)
        for i in range(5):
            model.append("行%d" % i)
        self.assertEqual(model.count, 3)
        self.assertEqual(model.lines, ["行2", "行3", "行4"])
        self.assertEqual(model.dump(), "行2\n行3\n行4")
        self.assertEqual(hints[-1], "行4")
        cleared = []
        model.cleared.connect(lambda: cleared.append(1))
        model.clear()
        self.assertEqual((model.count, cleared), (0, [1]))
        model.clear()                    # 空表再清不重复发信号
        self.assertEqual(cleared, [1])

    def test_default_limit_matches_panel(self):
        model = LogModel()
        self.assertEqual(model.maxLines, MAX_LINES)
        qml = os.path.join(ROOT, "ui", "qml", "components", "LogPanel.qml")
        with open(qml, encoding="utf-8") as f:
            self.assertIn("maxLines: %d" % MAX_LINES, f.read())

    # ------------------------------------------------------------------
    # 落盘（S21）：界面 800 行封顶，文件写全量
    # ------------------------------------------------------------------
    def _tmpdir(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def test_appends_go_to_file_with_timestamp(self):
        path = os.path.join(self._tmpdir(), "run_test.log")
        model = LogModel(max_lines=2, path=path)
        self.addCleanup(model.close_file)
        for i in range(4):
            model.append("行%d" % i)
        with open(path, encoding="utf-8") as f:
            rows = f.read().splitlines()
        self.assertEqual(model.lines, ["行2", "行3"], "界面按上限裁")
        self.assertEqual(len(rows), 4, "文件不受 800 行上限裁剪")
        self.assertTrue(rows[0].endswith("| 行0"), rows[0])
        self.assertRegex(rows[0], r"^\d\d:\d\d:\d\d \| 行0$")

    def test_attach_file_creates_the_folder(self):
        path = os.path.join(self._tmpdir(), "logs", "run_new.log")
        model = LogModel()
        self.assertTrue(model.attach_file(path))
        model.append("hello")
        model.close_file()
        with open(path, encoding="utf-8") as f:
            self.assertTrue(f.read().endswith("| hello\n"))

    def test_bad_path_does_not_break_the_log(self):
        """打不开文件只影响落盘：界面日志照常，不许抛。"""
        blocker = os.path.join(self._tmpdir(), "logs")
        with open(blocker, "w", encoding="utf-8") as f:
            f.write("占位")            # 同名文件占住目录位置
        model = LogModel()
        self.assertFalse(model.attach_file(os.path.join(blocker, "run.log")))
        model.append("照常显示")
        self.assertEqual(model.lines, ["照常显示"])

    def test_run_log_path_avoids_overwrite(self):
        folder = self._tmpdir()
        stamp = time.struct_time((2026, 12, 4, 15, 4, 5, 0, 0, 0))
        first = run_log_path(folder, stamp)
        open(first, "w").close()
        second = run_log_path(folder, stamp)
        self.assertTrue(first.endswith("run_20261204_150405.log"), first)
        self.assertTrue(second.endswith("run_20261204_150405_2.log"), second)


@unittest.skipUnless(HAVE_QT, "未安装 PySide6")
class DeviceModelTest(ModelTestCase):
    def make_model(self, adb=None, params=None):
        model = DeviceModel(log=self.logs.append, adb=adb, params=params,
                            threaded=False)
        self.addCleanup(model.deleteLater)
        return model

    def setUp(self):
        super().setUp()
        self.logs = []
        self.adb = FakeAdb()
        self.params = self.make()

    def test_refresh_fills_list(self):
        model = self.make_model(self.adb, self.params)
        self.assertEqual(model.devices, [])
        model.refresh()
        self.assertEqual(len(model.devices), 1)
        item = model.devices[0]
        self.assertEqual(item["serial"], "fake-serial")
        # 刷新时顺手读到了对外机型名，列表那行不再写内部型号（S10）
        self.assertEqual(item["label"], "fake-serial - HONOR V20")
        self.assertEqual(model.currentIndex, 0)
        self.assertFalse(model.busy)
        self.assertEqual(model.status, "发现 1 台设备")
        self.assertTrue(any("发现 1 台设备" in line for line in self.logs))

    def test_refresh_reads_the_friendly_model_name(self):
        """不点「连接」也要有机型：刷新时按序列号问一次 `getprop`（S10）。"""
        model = self.make_model(self.adb, self.params)
        model.refresh()
        self.assertEqual(self.adb.model_serial, "fake-serial")
        self.assertEqual(model.devices[0]["model"], "HONOR V20")
        self.assertEqual(model.modelName, "HONOR V20")
        self.assertFalse(model.connected, "只是刷新，不是连接")

    def test_refresh_keeps_the_listing_name_when_getprop_is_blank(self):
        """`getprop` 一个键都没有：列表保持 `devices -l` 的型号，不写空串。"""
        self.adb.model_name = ""
        model = self.make_model(self.adb, self.params)
        model.refresh()
        self.assertEqual(model.devices[0]["model"], "FakePhone")
        self.assertEqual(model.modelName, "")

    def test_model_name_falls_back_to_the_device_listing(self):
        """读不到机型名就退回 `adb devices -l` 的型号，预览里不空着。"""
        self.adb.model_name = ""
        model = self.make_model(self.adb, self.params)
        model.refresh()
        model.connectTo()
        self.assertEqual(model.modelName, "FakePhone")

    def test_connect_applies_shell_steps_and_scrcpy(self):
        model = self.make_model(self.adb, self.params)
        picked = []
        model.serialSelected.connect(picked.append)
        model.refresh()
        model.connectTo()

        self.assertTrue(model.connected)
        self.assertEqual(model.serial, "fake-serial")
        self.assertEqual(self.adb.serial, "fake-serial")
        # S10：预览右下角显示机型（`ro.config.marketing_name`），不是内部型号
        self.assertEqual(model.modelName, "HONOR V20")
        self.assertEqual([desc for desc, _ in self.adb.shell_steps],
                         ["保持屏幕常亮(USB 连接期间不自动锁屏)"])
        self.assertEqual(self.adb.scrcpy_args, ["--stay-awake", "--max-fps",
                                                "60"])
        self.assertEqual(picked, ["fake-serial"])
        self.assertIn("已连接", model.status)
        self.assertIn("1080x2310", model.status)
        joined = "\n".join(self.logs)
        self.assertIn("分辨率 1080x2310", joined)
        self.assertIn("scrcpy 镜像：fake-scrcpy", joined)

    def test_screen_off_note_says_preview_still_works(self):
        """勾了「关闭手机屏幕」只关显示，预览照常实时——别写“会停帧”。

        S6b-6 当时用 `input keyevent 223` 做实验得出“预览会停在关屏前那一帧”，
        S6b-6b 用真 scrcpy（`--stay-awake --turn-screen-off`）复现：设备状态仍是
        `mWakefulness=Awake`，三帧 sha 全不同。文案跟着一起改正。
        """
        self.params.setScrcpyOption("screen_off", True)
        model = self.make_model(self.adb, self.params)
        model.refresh()
        model.connectTo()
        self.assertIn("--turn-screen-off", self.adb.scrcpy_args)
        joined = "\n".join(self.logs)
        self.assertIn("右侧预览不受影响", joined)
        self.assertNotIn("停在关屏前", joined)

    def test_connect_without_device_just_logs(self):
        model = self.make_model(self.adb, self.params)
        model.connectTo()
        self.assertFalse(model.connected)
        self.assertIn("请先刷新并选择设备。", self.logs)

    def test_refresh_while_busy_is_ignored(self):
        model = self.make_model(self.adb, self.params)
        model.refresh()
        model._set_busy(True)            # 假装第一轮还没回来
        model.refresh()
        self.assertTrue(model.busy)
        model._set_busy(False)

    def test_error_keeps_device_unselected(self):
        """取分辨率失败要清掉 adb.serial，否则后续点击会打到上一台设备。"""
        adb = FakeAdb()

        def boom():
            raise AdbError("设备掉线")

        adb.get_resolution = boom
        model = self.make_model(adb, self.params)
        model.refresh()
        model.connectTo()
        self.assertFalse(model.connected)
        self.assertIsNone(adb.serial)
        self.assertIn("连接设备失败", model.status)


if __name__ == "__main__":
    unittest.main()
