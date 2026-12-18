# -*- coding: utf-8 -*-
"""参数模型（V4 S5.4）：QML 四页与 params.json 之间的双向绑定。

Tk 侧是"控件值即真相"——要用参数就去读控件；QML 的控件是临时对象，Loader
一换页就销毁，所以真相必须先落在 Python 这一侧。本模块就是那份真相：

    载入 → 校验/夹取 → 暴露成 Qt 属性 → 改动攒 800ms → 原子写回

写回只碰**受管键**（界面管得到的那十几个），`ocr_engine`、`ui_window` 这类手调项
原样保留——与 Tk 的 `_write_params` 同口径，两个外壳交替启动不会互相抹键。

`params.supermode` 是其中一个**段**（S7.5）：它不在上面两张字段表里，而是整段
归一化后读写（`core.supermode.normalize_config`），段内手写的 `expand_depth`
之类留给 S7.6 的键原样保留。

为什么防抖用单发 QTimer 重启而不是攒队列：连续拖动滑条时只有最后一次落盘，
这正是 `app_state.PARAMS_SAVE_DEBOUNCE_MS` 那 800ms 的含义（与 Tk 共用常量，
不各写一份数字）。

类型容错：params.json 是给人手改的，值可能是字符串、null、越界整数。
- **载入时只归一化不覆写**：手改的 `question_limit: 999` 比滑条量程大，界面
  按滑条上限显示，但文件里那 999 不动（“回退值不得回写配置”）；只有用户
  真的改了该键才重新接管。
- 真正认不出的值（`"abc"`）同样不覆写：记进 `_invalid`，写入时跳过该键。
"""

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from app_state import PARAMS_SAVE_DEBOUNCE_MS
from config import (APP_VERSION, DEFAULT_AI_WAIT_MS, DEFAULT_CLICK_RESPONSE_MS,
                    DEFAULT_ESSAY_PROMPT, DEFAULT_QUESTION_LIMIT,
                    DEFAULT_RECONNECT_TIMEOUT_MIN,
                    DEFAULT_SCROLL_SETTLE_MS,
                    DEFAULT_SCRCPY_OPTIONS, DEFAULT_STEP_MS, SCRCPY_OPTIONS)
from core import subjects as subject_list
from core import supermode as sm
from ui import settings, theme

PROMPT_KEY = "prompt"
# 简答题的指令（S22）：与选择题那串“只给字母”的分开存，答案来源各读各的
ESSAY_PROMPT_KEY = "essay_prompt"
THEME_KEY = "ui_theme"
SCRCPY_KEY = "scrcpy_options"
MODE_KEY = "ai_mode"
SUPERMODE_KEY = "supermode"

# AI 答案来源：内置浏览器（S6b 的真机路径）/ 外部窗口 + 剪贴板 + OCR（Tk 老路）
MODE_BROWSER = "browser"
MODE_WINDOW = "window"
AI_MODES = (MODE_BROWSER, MODE_WINDOW)
DEFAULT_AI_MODE = MODE_BROWSER

# (属性名, params 键, 默认值, 下限, 上限)；量程与 QML 滑条一致，越界一律夹住
INT_FIELDS = (
    ("aiWait", "delay_ai_wait_ms", DEFAULT_AI_WAIT_MS, 3000, 60000),
    ("clickResponse", "delay_click_response_ms", DEFAULT_CLICK_RESPONSE_MS,
     200, 10000),
    ("step", "delay_step_ms", DEFAULT_STEP_MS, 50, 3000),
    ("scrollSettle", "delay_scroll_settle_ms", DEFAULT_SCROLL_SETTLE_MS,
     200, 10000),
    ("questionLimit", "question_limit", DEFAULT_QUESTION_LIMIT, 1, 200),
    # 断线自愈（S8）：设备掉线后最多等几分钟，超了才真停
    ("reconnectTimeout", "reconnect_timeout_min",
     DEFAULT_RECONNECT_TIMEOUT_MIN, 1, 60),
)

# (属性名, params 键, 默认值)；默认值与 Tk 的 _load_params 逐项一致
BOOL_FIELDS = (
    ("saveRecords", "save_session_records", True),
    ("saveResultScreens", "save_result_screens", False),
    ("saveQuestionScreens", "save_question_screens", False),
    ("autoScroll", "auto_scroll_bottom", False),
    ("topmost", "window_topmost", False),
    ("browserHidden", "browser_hidden_during_run", True),
    # 延时自动判定（S10）：开着就不吃四个延时滑条，AI 回答改成“页面稳定就取”
    ("delayAuto", "delay_auto", True),
    # 答题数量上限开关（S10）：关掉时上限交给超能模式按“已答/未答”自己算
    ("questionLimitEnabled", "question_limit_enabled", True),
)

# params 键 → 该键变化时该发的信号名（QML 的 notify 靠它逐项刷新）
_SIGNALS = {
    "delay_ai_wait_ms": "aiWaitChanged",
    "delay_click_response_ms": "clickResponseChanged",
    "delay_step_ms": "stepChanged",
    "delay_scroll_settle_ms": "scrollSettleChanged",
    "question_limit": "questionLimitChanged",
    "reconnect_timeout_min": "reconnectTimeoutChanged",
    "save_session_records": "saveRecordsChanged",
    "save_result_screens": "saveResultScreensChanged",
    "save_question_screens": "saveQuestionScreensChanged",
    "auto_scroll_bottom": "autoScrollChanged",
    "window_topmost": "topmostChanged",
    "browser_hidden_during_run": "browserHiddenChanged",
    "delay_auto": "delayAutoChanged",
    "question_limit_enabled": "questionLimitEnabledChanged",
    SUPERMODE_KEY: "supermodeChanged",
}


def _parse_int(value, default):
    """只接受能无损转成 int 的值；认不出时返回 (default, False)。"""
    if isinstance(value, bool) or value is None:
        return default, False
    if isinstance(value, int):
        return value, True
    if isinstance(value, float) and value.is_integer():
        return int(value), True
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip()), True
    return default, False


def _clamp(number, low, high):
    return max(low, min(high, number))


def normalize_mode(value):
    """AI 模式归一化；认不出返回 None（调用方保持原值，不覆写文件）。"""
    text = str(value or "").strip().lower()
    return text if text in AI_MODES else None


def _parse_bool(value, default):
    """字符串 "false"/"0"/空串都按假；认不出的类型返回 (default, False)。"""
    if isinstance(value, bool):
        return value, True
    if isinstance(value, (int, float)):
        return bool(value), True
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True, True
        if text in ("false", "0", "no", "off", ""):
            return False, True
    return default, False


# 量程表放在类外：属性 setter 要按它夹取，类体里引用模块常量比引用自身属性稳
_INT_BOUNDS = {key: (low, high) for _n, key, _d, low, high in INT_FIELDS}


class ParamsModel(QObject):
    """params.json 的 Qt 侧真相。属性名是给 QML 的短名，键名保持文件里的原样。"""

    changed = Signal(str)        # 受管键变化（键名），给日志与调试用
    saved = Signal()             # 落盘成功
    saveFailed = Signal(str)     # 落盘失败（错误描述）

    aiWaitChanged = Signal()
    clickResponseChanged = Signal()
    stepChanged = Signal()
    scrollSettleChanged = Signal()
    questionLimitChanged = Signal()
    reconnectTimeoutChanged = Signal()
    promptChanged = Signal()
    essayPromptChanged = Signal()      # 简答题指令（S22），与 promptChanged 同款
    themeKeyChanged = Signal()
    topmostChanged = Signal()
    saveRecordsChanged = Signal()
    saveResultScreensChanged = Signal()
    saveQuestionScreensChanged = Signal()
    autoScrollChanged = Signal()
    browserHiddenChanged = Signal()
    delayAutoChanged = Signal()
    questionLimitEnabledChanged = Signal()
    aiModeChanged = Signal()
    scrcpyOptionsChanged = Signal()
    supermodeChanged = Signal()      # 超能模式段任一字段变化（QML 只挂这一个）

    def __init__(self, path, parent=None, interval=PARAMS_SAVE_DEBOUNCE_MS):
        super().__init__(parent)
        self._path = path
        self._data = {}
        self._invalid = set()      # 文件里有、但认不出的键；写回时跳过
        self._theme = theme.DEFAULT_THEME
        self._mode = DEFAULT_AI_MODE
        self._scrcpy = []
        self._supermode = sm.normalize_config(None)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(int(interval))
        self._timer.timeout.connect(self.flush)
        self.reload(notify=False)

    # ------------------------------------------------------------------
    # 载入与写回
    # ------------------------------------------------------------------
    def reload(self, notify=True):
        """重新读文件（手改 params.json 后调一次即可）。

        越界值保留原值（界面自己按量程显示），认不出的值记进 `_invalid`，
        写回时跳过——两条都是为了不把人的手改抹成默认值。
        """
        raw = settings.read_params(self._path)
        self._invalid = set()
        for _name, key, default, _low, _high in INT_FIELDS:
            number, ok = _parse_int(raw.get(key), default)
            if not ok and key in raw:
                self._invalid.add(key)
            self._data[key] = number
        for _name, key, default in BOOL_FIELDS:
            flag, ok = _parse_bool(raw.get(key), default)
            if not ok and key in raw:
                self._invalid.add(key)
            self._data[key] = flag
        # 两串指令（S22）：选择题 / 简答题，认不出类型的记进 `_invalid` 不覆写
        for key in (PROMPT_KEY, ESSAY_PROMPT_KEY):
            text = raw.get(key)
            self._data[key] = text if isinstance(text, str) else ""
            if key in raw and not isinstance(text, str):
                self._invalid.add(key)
        self._theme = theme.from_params(raw)
        if THEME_KEY in raw and raw.get(THEME_KEY) != self._theme:
            self._invalid.add(THEME_KEY)
        mode = normalize_mode(raw.get(MODE_KEY))
        if mode is None:
            mode = DEFAULT_AI_MODE
            if MODE_KEY in raw:
                self._invalid.add(MODE_KEY)
        self._mode = mode
        picked = raw.get(SCRCPY_KEY)
        if not isinstance(picked, list):
            picked = list(DEFAULT_SCRCPY_OPTIONS)
            if SCRCPY_KEY in raw:
                self._invalid.add(SCRCPY_KEY)
        self._scrcpy = [opt["key"] for opt in SCRCPY_OPTIONS
                        if opt["key"] in picked]
        smoke = raw.get(SUPERMODE_KEY)
        self._supermode = sm.normalize_config(smoke)
        if SUPERMODE_KEY in raw and not isinstance(smoke, dict):
            self._invalid.add(SUPERMODE_KEY)
        # 上限开关跟着超能模式走（S10）：文件里**没写这一项**时按超能模式推，
        # 开着超能就默认关掉手动上限（题数按识别到的已答/未答算）。
        # 写过的——哪怕与联动相反——一律照文件走：用户手动打开上限是允许的。
        if "question_limit_enabled" not in raw:
            self._data["question_limit_enabled"] = not self._get_sm_enabled()
        if notify:
            self._notify_all()

    def updates(self):
        """要写进 params.json 的受管键（prompt 去尾空白；`_invalid` 不参与）。"""
        data = dict(self._data)
        data[PROMPT_KEY] = self._data[PROMPT_KEY].strip()
        data[ESSAY_PROMPT_KEY] = self._data[ESSAY_PROMPT_KEY].strip()
        data[THEME_KEY] = self._theme
        data[MODE_KEY] = self._mode
        data[SCRCPY_KEY] = list(self._scrcpy)
        data[SUPERMODE_KEY] = dict(self._supermode)
        data["app_version"] = APP_VERSION
        for key in self._invalid:
            data.pop(key, None)
        return data

    @Slot()
    def flush(self):
        """立即落盘（关窗 / 切页 / Tk 那边要读之前调）。"""
        self._timer.stop()
        error = settings.write_params(self._path, self.updates())
        if error:
            self.saveFailed.emit(error)
        else:
            self.saved.emit()

    @Slot()
    def reloadFromDisk(self):
        """给 QML 的槽：外部改了文件后重新载入。"""
        self.reload()

    def _touch(self, key):
        """记一次改动：通知、发 changed、把 800ms 防抖重新计时。"""
        self.changed.emit(key)
        self._timer.start()

    def _set_int(self, key, value):
        low, high = _INT_BOUNDS[key]
        number, _ok = _parse_int(value, self._data[key])
        new = _clamp(number, low, high)
        if new == self._data[key]:
            self._invalid.discard(key)     # 用户确认了这个值，可以重新接管
            return
        self._data[key] = new
        self._invalid.discard(key)
        getattr(self, _SIGNALS[key]).emit()
        self._touch(key)

    def _set_bool(self, key, value):
        new, _ok = _parse_bool(value, self._data[key])
        if new == self._data[key]:
            self._invalid.discard(key)
            return
        self._data[key] = new
        self._invalid.discard(key)
        getattr(self, _SIGNALS[key]).emit()
        self._touch(key)

    # ------------------------------------------------------------------
    # 属性：数值
    # ------------------------------------------------------------------
    # 类体里定义的小工具：QML 要的是 notify 信号对象，所以按名字取类命名空间里
    # 已经定义好的信号（这时 ParamsModel 这个名字还没绑，不能用 getattr 绕）
    def _int_prop(key, signal):
        return Property(int,
                        lambda self: self._data[key],
                        lambda self, v: self._set_int(key, v),
                        notify=signal)

    def _bool_prop(key, signal):
        return Property(bool,
                        lambda self: self._data[key],
                        lambda self, v: self._set_bool(key, v),
                        notify=signal)

    aiWait = _int_prop("delay_ai_wait_ms", aiWaitChanged)
    clickResponse = _int_prop("delay_click_response_ms", clickResponseChanged)
    step = _int_prop("delay_step_ms", stepChanged)
    scrollSettle = _int_prop("delay_scroll_settle_ms", scrollSettleChanged)
    questionLimit = _int_prop("question_limit", questionLimitChanged)
    reconnectTimeout = _int_prop("reconnect_timeout_min",
                                 reconnectTimeoutChanged)

    saveRecords = _bool_prop("save_session_records", saveRecordsChanged)
    saveResultScreens = _bool_prop("save_result_screens",
                                   saveResultScreensChanged)
    saveQuestionScreens = _bool_prop("save_question_screens",
                                     saveQuestionScreensChanged)
    autoScroll = _bool_prop("auto_scroll_bottom", autoScrollChanged)
    topmost = _bool_prop("window_topmost", topmostChanged)
    browserHidden = _bool_prop("browser_hidden_during_run",
                              browserHiddenChanged)
    delayAuto = _bool_prop("delay_auto", delayAutoChanged)
    questionLimitEnabled = _bool_prop("question_limit_enabled",
                                     questionLimitEnabledChanged)

    # ------------------------------------------------------------------
    # 属性：文本 / 主题 / scrcpy 选项
    # ------------------------------------------------------------------
    def _get_prompt(self):
        return self._data[PROMPT_KEY]

    def _set_prompt(self, value):
        text = "" if value is None else str(value)
        if text == self._data[PROMPT_KEY]:
            self._invalid.discard(PROMPT_KEY)
            return
        self._data[PROMPT_KEY] = text
        self._invalid.discard(PROMPT_KEY)
        self.promptChanged.emit()
        self._touch(PROMPT_KEY)

    prompt = Property(str, _get_prompt, _set_prompt, notify=promptChanged)

    def _get_essay_prompt(self):
        return self._data[ESSAY_PROMPT_KEY]

    def _set_essay_prompt(self, value):
        text = "" if value is None else str(value)
        if text == self._data[ESSAY_PROMPT_KEY]:
            self._invalid.discard(ESSAY_PROMPT_KEY)
            return
        self._data[ESSAY_PROMPT_KEY] = text
        self._invalid.discard(ESSAY_PROMPT_KEY)
        self.essayPromptChanged.emit()
        self._touch(ESSAY_PROMPT_KEY)

    essayPrompt = Property(str, _get_essay_prompt, _set_essay_prompt,
                           notify=essayPromptChanged)

    def _get_essay_prompt_default(self):
        """界面「恢复默认」用的那串字（与选择题的默认指令不同）。"""
        return DEFAULT_ESSAY_PROMPT

    essayPromptDefault = Property(str, _get_essay_prompt_default,
                                  constant=True)

    def _get_theme(self):
        return self._theme

    def _set_theme(self, value):
        new = theme.normalize(value)
        if new == self._theme:
            self._invalid.discard(THEME_KEY)
            return
        self._theme = new
        self._invalid.discard(THEME_KEY)
        self.themeKeyChanged.emit()
        self._touch(THEME_KEY)

    themeKey = Property(str, _get_theme, _set_theme, notify=themeKeyChanged)

    def _get_mode(self):
        return self._mode

    def _set_mode(self, value):
        """只认 browser / window；认不出就保持原值（不覆写文件）。"""
        new = normalize_mode(value)
        if new is None or new == self._mode:
            return
        self._mode = new
        self._invalid.discard(MODE_KEY)
        self.aiModeChanged.emit()
        self._touch(MODE_KEY)

    aiMode = Property(str, _get_mode, _set_mode, notify=aiModeChanged)

    def _get_scrcpy(self):
        return list(self._scrcpy)

    scrcpyOptions = Property(list, _get_scrcpy, notify=scrcpyOptionsChanged)

    def _get_choices(self):
        """连接时可勾的全部选项（键 + 中文名），QML 直接 Repeater。"""
        return [{"key": opt["key"], "label": opt["label"]}
                for opt in SCRCPY_OPTIONS]

    scrcpyChoices = Property(list, _get_choices, constant=True)

    @Slot(str, result=bool)
    def scrcpyOn(self, key):
        """给 QML 的槽：固定住返回类型，绑定不用猜 JS 类型。

        注意：只读这里不会建立依赖，QML 里要接 `scrcpyOptions` 触发刷新。
        """
        return key in self._scrcpy

    @Slot(str, bool)
    def setScrcpyOption(self, key, on):
        known = any(opt["key"] == key for opt in SCRCPY_OPTIONS)
        if not known:
            return
        enabled = bool(on)
        if enabled == (key in self._scrcpy):
            return
        if enabled:
            self._scrcpy.append(key)
        else:
            self._scrcpy.remove(key)
        # 按 SCRCPY_OPTIONS 的固定顺序排：勾选先后不同但落盘结果一致，
        # params.json 的 diff 才只反映“改了什么”
        order = [opt["key"] for opt in SCRCPY_OPTIONS]
        self._scrcpy.sort(key=order.index)
        self._invalid.discard(SCRCPY_KEY)
        self.scrcpyOptionsChanged.emit()
        self._touch(SCRCPY_KEY)

    # ------------------------------------------------------------------
    # 属性：超能模式段（S7.5）
    # ------------------------------------------------------------------
    def _set_supermode(self, **changes):
        """改段里某个字段：先归一化再比，值没变就不发信号、也不落盘。

        归一化会补全缺键（`enabled` 等），所以这里比较的是“归一化后的整段”；
        用户删空步骤链时 `normalize_config` 会补回默认三步——步骤链不允许为空。
        """
        fresh = dict(self._supermode)
        fresh.update(changes)
        new = sm.normalize_config(fresh)
        self._invalid.discard(SUPERMODE_KEY)
        if new == self._supermode:
            return
        self._supermode = new
        self.supermodeChanged.emit()
        self._touch(SUPERMODE_KEY)

    def _get_sm_enabled(self):
        return bool(self._supermode.get("enabled"))

    def _set_sm_enabled(self, value):
        flag = bool(value)
        was = self._get_sm_enabled()
        self._set_supermode(enabled=flag)
        if flag == was:
            return
        # 上限开关跟着超能模式走（S10，按用户口径）：
        # - 开超能 → 自动关掉手动上限，题数按识别到的“已答/未答”算
        #   （用户也可以再手动打开，那时手动值优先，见 core/session.py）
        # - 关超能 → 自动打开手动上限，界面上置灰不可再关
        self._set_bool("question_limit_enabled", not flag)

    supermodeEnabled = Property(bool, _get_sm_enabled, _set_sm_enabled,
                                notify=supermodeChanged)

    def _get_sm_package(self):
        return self._supermode.get("package") or sm.DEFAULT_PACKAGE

    def _set_sm_package(self, value):
        text = "" if value is None else str(value).strip()
        self._set_supermode(package=text or sm.DEFAULT_PACKAGE)

    supermodePackage = Property(str, _get_sm_package, _set_sm_package,
                                notify=supermodeChanged)

    def _get_sm_steps_text(self):
        return sm.steps_to_text(self._supermode.get("steps"))

    def _set_sm_steps_text(self, value):
        words = sm.split_steps("" if value is None else str(value))
        self._set_supermode(steps=[{"find": word} for word in words])

    supermodeStepsText = Property(str, _get_sm_steps_text, _set_sm_steps_text,
                                  notify=supermodeChanged)

    def _get_sm_steps(self):
        return sm.step_words(self._supermode)

    supermodeSteps = Property(list, _get_sm_steps, notify=supermodeChanged)

    def _get_sm_step_count(self):
        return len(sm.step_words(self._supermode))

    supermodeStepCount = Property(int, _get_sm_step_count,
                                  notify=supermodeChanged)

    def _get_sm_subjects(self):
        """刷题清单（S11）：用户写的那一行字，空串 = 不筛选。"""
        return self._supermode.get("subjects") or ""

    def _set_sm_subjects(self, value):
        # 显式空串要保留（= 不筛选）：normalize_config 只在“缺键”时才补默认
        self._set_supermode(subjects="" if value is None else str(value).strip())

    supermodeSubjects = Property(str, _get_sm_subjects, _set_sm_subjects,
                                 notify=supermodeChanged)

    def _get_sm_subjects_default(self):
        """界面「恢复默认」用的那串字。"""
        return subject_list.DEFAULT_TEXT

    supermodeSubjectsDefault = Property(str, _get_sm_subjects_default,
                                        constant=True)

    def _get_sm_essay_subjects(self):
        """简答题清单（S22）：同上面那行的写法，空串 = 不刷简答题。"""
        return self._supermode.get("essay_subjects") or ""

    def _set_sm_essay_subjects(self, value):
        # 与选择题同一口径：显式空串保留，只有缺键才由归一化补默认
        self._set_supermode(essay_subjects="" if value is None
                            else str(value).strip())

    supermodeEssaySubjects = Property(str, _get_sm_essay_subjects,
                                      _set_sm_essay_subjects,
                                      notify=supermodeChanged)

    def _get_sm_essay_subjects_default(self):
        return subject_list.DEFAULT_ESSAY_TEXT

    supermodeEssaySubjectsDefault = Property(str, _get_sm_essay_subjects_default,
                                             constant=True)

    def _get_sm_use_cdp(self):
        return self._supermode.get("data_source") == "cdp"

    def _set_sm_use_cdp(self, value):
        self._set_supermode(data_source="cdp" if value else "ocr")

    supermodeUseCdp = Property(bool, _get_sm_use_cdp, _set_sm_use_cdp,
                               notify=supermodeChanged)

    def _get_sm_source(self):
        return self._supermode.get("data_source", sm.DEFAULT_SOURCE)

    supermodeSource = Property(str, _get_sm_source, notify=supermodeChanged)

    def supermode_config(self):
        """整段只读副本（dict）：启动时做参数快照用，QML 不读它。

        `steps` 逐项复制：只做浅拷贝的话，调用方往列表里 append 会改到模型
        自己的步骤链——快照就该是“拍下来之后谁也不影响谁”。
        """
        out = dict(self._supermode)
        steps = out.get("steps")
        if isinstance(steps, list):
            out["steps"] = [dict(entry) if isinstance(entry, dict) else entry
                            for entry in steps]
        return out

    # ------------------------------------------------------------------
    def scrcpyFlags(self):
        """把勾选项翻译成 (scrcpy 参数, adb shell 步骤, 文案列表)。"""
        picked = [opt for opt in SCRCPY_OPTIONS if opt["key"] in self._scrcpy]
        flags = tuple(f for opt in picked for f in opt["scrcpy"])
        steps = tuple(s for opt in picked for s in opt["shell"])
        return flags, steps, [opt["label"] for opt in picked]

    def _notify_all(self):
        for signal_name in _SIGNALS.values():
            getattr(self, signal_name).emit()
        self.promptChanged.emit()
        self.essayPromptChanged.emit()
        self.themeKeyChanged.emit()
        self.aiModeChanged.emit()
        self.scrcpyOptionsChanged.emit()
