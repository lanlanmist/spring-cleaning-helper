"""运行期共享的状态常量与参数快照。

这些定义原先写在 Tk 外壳的模块级，拆分时 vision / ai_bridge / ocr_app_tk 等多个
模块都要引用它们；放在独立模块可避免各 mixin 之间互相 import 造成循环依赖。

那几个 Tk 模块已随 S5.5b 删除，如今只剩 `core/state.py` 与 Qt 侧的参数模型在用；
保留独立模块的理由依然是“零 UI 依赖，测试可以直接 import”。
"""

import re
from dataclasses import dataclass, field

# --- 页面状态（按优先级判定） ---
STATE_QUESTION = "question"     # 答题页（检测到选项/查看提示）
STATE_SUBMITTED = "submitted"   # 已选择，出现"确定"
STATE_RESULT = "result"         # 已判分，出现"下一题"
STATE_GROUP_END = "group_end"   # 组结束，出现"再来一组"
STATE_UNKNOWN = "unknown"
# --- 断线自愈（V4 S8）：与页面无关的两种运行期状态 ---
STATE_PAUSED_OFFLINE = "paused_offline"   # 设备不在了，任务挂起
STATE_RECONNECTING = "reconnecting"       # 正在按节奏重连（界面显示 (n)）

# --- AI 全页面提纯答案用的行级正则 ---
AI_PAGE_OPTION_RE = re.compile(r"^\s*[A-H]\s*[.。:：]")            # "A. xxx" 选项行
AI_PAGE_LETTER_RE = re.compile(                                    # 独立答案字母行："A"、"A,C"
    r"^\s*([A-H](?:\s*[,，、]\s*[A-H])*)\s*[.。]?\s*$")
AI_PAGE_ANSWER_WORD_RE = re.compile(                               # "答案：A" 行
    r"答案\s*[:：]?\s*([A-H](?:\s*[,，、]\s*[A-H])*)")

PARAMS_SAVE_DEBOUNCE_MS = 800   # 参数改动合并写入的延迟（毫秒）


@dataclass(frozen=True)
class RunConfig:
    """一次自动化运行的参数快照。

    工作线程全程只读此对象，不再访问 Tk 控件（Entry / Text / BooleanVar
    均非线程安全）；运行期间在界面上的改动要到下次启动才生效。
    """

    prompt: str
    ai_wait_ms: int
    click_response_ms: int
    step_ms: int
    scroll_settle_ms: int
    question_limit: int
    save_records: bool
    save_shots: bool
    save_questions: bool
    auto_scroll: bool
    # 超能模式段（S7.6）：归一化后的 `params.supermode` 整段快照；空 dict
    # 表示没启用/没配。放这里是为了让工作线程只读快照，不回头读 ParamsModel。
    supermode: dict = field(default_factory=dict)
    # 断线自愈（S8）：设备掉线后最多等多少分钟才真停（0 表示用 config 默认值）
    reconnect_timeout_min: int = 0
    # 延时自动判定（S10）：True 时上面四个 delay 字段不生效，改由 Session /
    # 答案来源按页面状态决定（AI 回答改成“稳定就取”）。
    delay_auto: bool = False
    # 答题数量上限开关（S10）：False 表示上限交给超能模式的识别结果
    # （`SupermodeFlow.auto_limit()`）；True 时按 `question_limit` 手动值。
    question_limit_enabled: bool = True
    # 简答题的 prompt（S22）：与选择题那串“只给字母”的指令分开存，
    # 空串时答案来源会退回 `config.DEFAULT_ESSAY_PROMPT`
    essay_prompt: str = ""
