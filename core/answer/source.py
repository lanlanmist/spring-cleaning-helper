# -*- coding: utf-8 -*-
"""内置浏览器的答案来源（V4 S6b）：一问一答的编排层。

`Session` 只认一个可调用对象（`core/session.py`）：

    answerer(question_text, options, miss) -> "B" / "AC" / None

`AiAnswerSource`（`core/aibridge.py`）是"外部窗口 + 剪贴板 + pyautogui + OCR"
那一条；这里是同接口的第二实现，把"发、等、读、提纯"换成内置浏览器：

    browser.send_text(题面) → wait.AnswerWaiter 盯页面 → extract.extract_answer

`browser` 只需要四个方法（`ui/browser.py` 的 `BrowserModel` 满足，测试用假的）：

    probe()            -> wait.Probe   页面此刻的三件事
    send_text(text)    -> str          pagejs 的发送回值，非 clicked/enter 即失败
    read_reply()       -> str          最后一条助手消息的纯文本

本模块**不 import Qt**：`BrowserModel` 是 QObject，但这里只按鸭子类型调用，
于是整套编排能在无 WebEngine、无显示的环境里回归。

两个容易把答案读错的地方，这里各有一道闸：

1. **发送前的旧回复**：发完题到新回复出现之间，页面上的"最后一条助手消息"
   还是上一题的。所以先记 baseline，稳定判定里凡 `text == baseline` 一律按
   "仍在生成"处理，直到看见第一次变化（`_fresh_probe`）。
2. **上一轮还没结束就发下一题**：发送前探一次，还在生成（有停止键）就先等它
   静下来，否则新题会插进上一条回答里（`_ensure_idle`）。

还有一个真机才看得出的坑：**发送键的可用性不能当"这一轮结束了"用**。发完题后
输入框是空的，很多站点的发送键此刻就是禁用态（Kimi 的 `send-button-container
disabled`、DeepSeek 的 `aria-disabled=true`），拿它要求"稳定"的结果是每题都
死等超时。所以本模块把探针里的 `send_enabled` 一律按 True 看，**稳定只靠
"无停止键 + 文本不再变"**（S6a 的 `wait.py` 仍保留原语义，它自己的测试不
受影响）。

第二个真机坑在发送那一头：`send_js` 回 `clicked` 只说明点到了按钮。Kimi
未登录时点发送只会弹登录面板，输入框里的字原封不动，随后就是一整轮空回复。
所以 `ui/browser.py:send_text` 点完之后会再看一眼输入框，字还在就改报
`pagejs.NO_SEND`，本模块据此直接跳过本题并提示去登录，不白等一个上限。

第三个真机坑（豆包 2026-11-27）：选择器命中的可能是**外层包装**，真正
可点的 `<button>` 在它内部，click 只往上冒泡，等于点了没反应。`send_js`
现在一律先往内部找 button 再派 pointerdown→click 五连。若这样还是发不出去
（`NO_SEND`），说明不是“重发一次就好”的小毛病——本模块会调 `fatal` 回调
让外壳立即停机，而不是一题一题地把同一题重发到失败上限。

第五个真机坑（S7.8 接入 CDP 取题之后）：题干从 DOM 读出来又干净又完整，豆包
反而先走一遍"搜索 / 深度思考"再吐字，15s 里一个新字都没有——停止键在、文本
还是上一题。原来这种"仍在生成但没新文本"直接算一次 miss，三次就把整轮叫停。
现在超时后会复查一次页面：还挂着停止键就再宽限一轮（`GRACE_ROUNDS`），仍不
发话才认命；页面已经不生成（发送没生效）则立刻放过本题。

等待上限取 `config.ai_wait_ms`（参数页可调，默认 15s），超过就按"部分结果"
交给提纯——与 S6a 的约定一致，不猜、不无限等。
"""

import re
import time

from config import AI_RETRY_TIP, AUTO_AI_WAIT_S, DEFAULT_ESSAY_PROMPT
from core.answer import pagejs
from core.answer.extract import extract_answer, looks_multi
from core.answer.wait import (POLL_S, STABLE_POLLS, STOPPED, STABLE, TIMEOUT,
                              AnswerWaiter, Probe)
from core.hooks import NULL_HOOKS, emit

# 发送后等"页面开始回应"的上限：多数站点 1s 内就会把发送键变灰或开始吐字。
# 超时不算失败——有的站点两样都不给，那就直接进稳定判定
STARTED_TIMEOUT_S = 3.0
STARTED_POLL_S = 0.1
# 轮询次数上限：注入的 sleep 若不推进时钟（写错的可注入实现），也不该死循环
STARTED_POLL_CAP = 200
# 等待上限的下限：参数被手改成 0 时也不能"发完立刻判稳定"
MIN_TIMEOUT_S = 3.0

# 最后一次文本变化后再静默这么久才允许判稳定。真机上文心一言的首包是
# 一句占位词（“信息整理中”），网络等待期文本悉数停滞 0.6s，只靠
# “连续两次轮询不变”会把占位词当成答案（2026-11-27 真机）。
SETTLE_S = 0.9
# 比这更短、且不含任何选项字母的文本，按站点的占位词处理
PLACEHOLDER_MAX_LEN = 12
# 超时且没看见新文本时，若页面仍在生成（还挂着停止键）就再宽限几轮。
# 豆包的"搜索 / 深度思考"能稳稳超过一个 ai_wait_ms（S7.8 真机，15s 一个字没吐）
GRACE_ROUNDS = 1


def _default_sleep(seconds):
    """未注入 sleep 时的默认实现；返回值与项目其余部分同约定（False = 未停止）。"""
    time.sleep(seconds)
    return False


def _option_text(info):
    """`{letter: info}` 里的 info → 选项文本；dict / str / None 都认。"""
    if isinstance(info, dict):
        return str(info.get("text") or "")
    return "" if info is None else str(info)


class _FreshProbe:
    """稳定判定用的探针：还没看见新回复时，把旧回复当"仍在生成"。

    除了改探针，还记两件事：

    - `changed`：整轮下来一次都没看见新回复，说明页面根本没吐新回复，
      这时超时返回的"部分文本"其实是**上一题的答案**——宁可交白卷也不能
      拿它充数，由调用方看 `changed` 拦下；
    - 文本最后一次变动的时刻：流式回答中间会有停顿，占位词（“信息整理中”）
      也会停在那里，所以还要再静默 `SETTLE_S` 才算稳定。

    “有没有新回复”靠两件事合起来判：文本变了，**或者**助手消息的条数变多了
    （`count`）。只看文本会在相邻两题答案相同时误判成“没回复”——2026-11-27
    整组回归第 3、4 题都答 A，豆包 1 秒就回了新回复，却因文本与上一题
    一字不差而被重试三次后停机。条数给 0（老站点不返回）时退回只看文本。

    两种文本一律不算稳定：空文本（首包未到），以及“很短又不带任何选项
    字母”的文本（站点的占位词）。

    `send_enabled` 一律重写成 True：发送键在空输入框时本来就是禁用的，
    拿它当"生成结束"会在每题都白等到超时（真机校准时才发现）。

    "有没有新回复"还有第三个凭据：最后一条助手消息的 `msg_id`。豆包会把老
    节点摘掉，`count` 涨到 4 就不动了，相邻两题答案再一样时文本/条数双双
    不变——2026-12-01 三轮真机都栽在这儿（每轮都在某道"答案与上一题相同"
    的题上被算成没回复，三次后停机）。站点给出唯一编号时以它为准。
    """

    def __init__(self, owner, baseline, letters=None, now=None, count=0,
                 msg_id="", placeholder_len=PLACEHOLDER_MAX_LEN):
        self._owner = owner
        self._baseline = baseline
        self._baseline_count = int(count or 0)
        self._baseline_id = str(msg_id or "")
        self._letters = [str(x) for x in (letters or ()) if str(x)]
        self._now = now or (lambda: 0.0)
        # 简答题（S22）传 0：短答案（“加强校验”）是正常答案，不是占位词
        self._placeholder_len = int(placeholder_len)
        self.changed = False
        self._last = None
        self._changed_at = None

    def _placeholder(self, text):
        """短文本里连一个选项字母都没有 → 站点的占位词（信息整理中/搜索中）。"""
        if self._placeholder_len <= 0:
            return False
        if len(text) >= self._placeholder_len:
            return False
        upper = text.upper()
        return not any(letter.upper() in upper for letter in self._letters)

    def __call__(self):
        current = self._owner._probe_once()
        now = self._now()
        if current.text != self._last:
            self._last = current.text
            self._changed_at = now
        grew = current.count > self._baseline_count
        new_id = bool(current.msg_id) and current.msg_id != self._baseline_id
        if grew or new_id or (current.text and current.text != self._baseline):
            self.changed = True
        stale = (bool(self._baseline) and current.text == self._baseline
                 and not grew and not new_id)
        quiet_for = 0.0 if self._changed_at is None else now - self._changed_at
        unsettled = (stale or not current.text or quiet_for < SETTLE_S
                     or self._placeholder(current.text))
        return Probe(has_stop=True if unsettled else current.has_stop,
                     text=current.text, send_enabled=True,
                     count=current.count, msg_id=current.msg_id)


class _IdleProbe:
    """判断"上一轮是否还在生成"只看停止键（发送键的可用性在空输入框上是常态）。"""

    def __init__(self, owner):
        self._owner = owner

    def __call__(self):
        probe = self._owner._probe_once()
        return Probe(has_stop=probe.has_stop, text=probe.text,
                     send_enabled=True)


class BrowserAnswerSource:
    """把"问一次内置浏览器"组合成 `Session.answerer`。"""

    def __init__(self, browser, config, hooks=None, clock=None, sleep=None,
                 log=None, should_stop=None, fatal=None):
        """
        browser: probe() / send_text(text) / read_reply() 三个方法
        config : 至少提供 prompt / ai_wait_ms
        sleep  : sleep(seconds) -> True 表示被要求停止（与项目其余部分同约定）
        clock  : clock() -> 秒（测试注入假时钟，不必真等）
        should_stop: 额外的停止查询（外壳的 stop_event.is_set）
        fatal  : fatal(message) —— 遇到“再试也没用”的错（比如题发不出去）就调它，
                 由外壳停机；不注入则只记日志
        """
        self.browser = browser
        self.cfg = config
        self._hooks = hooks or NULL_HOOKS
        self._clock = clock
        # 睡眠是**可调用对象**（sleep(seconds) -> True 表示停止）。
        # 注意不能存成方法再交给 AnswerWaiter：那边是 self._sleep(seconds)，
        # 传绑方法会多一个 self 参数
        self._sleep = sleep or _default_sleep
        self._log_fn = log
        self._should_stop = should_stop or (lambda: False)
        self._fatal = fatal

    # ------------------------------------------------------------------
    # 入口
    # ------------------------------------------------------------------
    def __call__(self, question_text, options, miss=0):
        """发给内置浏览器并读回答案字母；读不到返回 None（上层换问法或跳过）。"""
        if not options:
            return None
        if self._should_stop():
            return None
        before = self._ensure_idle()
        if before is None:
            return None

        baseline = self._reply_text()
        baseline_count = before.count
        text = self._compose(question_text, options, miss)
        result = self._send(text)
        if not pagejs.send_ok(result):
            hint = ("登录态可能已失效，请到“AI 网页”页登录后再跑。"
                    if result == pagejs.NO_SEND else "")
            self._log("内置浏览器没能发出题目（%s），本题跳过。%s"
                      % (pagejs.describe(result), hint))
            if result == pagejs.NO_SEND:
                self._stop_run("内置浏览器发不出题目（点了发送键但输入框里的字"
                               "没被收走），本次任务已停止。请到“AI 网页”页确认"
                               "已登录、且页面上能手动把题发出去。")
            return None

        self._wait_started(baseline, baseline_count)
        started = self._now()
        fresh = _FreshProbe(self, baseline, letters=options.keys(),
                            now=self._now, count=baseline_count,
                            msg_id=before.msg_id)
        status, reply = self._make_waiter(fresh).run()
        grace = 0
        while (status == TIMEOUT and not fresh.changed
               and grace < GRACE_ROUNDS and self._still_generating()):
            grace += 1
            self._log("等了 %.0fs 页面还在生成（一个新字都没吐），再宽限 %.0fs…"
                      % (self._now() - started, self._timeout_s()))
            status, reply = self._make_waiter(fresh).run()
        waited = self._now() - started
        if status == STOPPED:
            return None
        if baseline and not fresh.changed:
            # 页面上还是上一题的回复：不能把旧答案当新答案
            self._log("没等到新回复（页面上还是上一题的答案），本题跳过。")
            return None
        return self._extract(question_text, options, status, reply, waited)

    # ------------------------------------------------------------------
    # 题面
    # ------------------------------------------------------------------
    def _compose(self, question_text, options, miss):
        """prompt + 题干 + 选项行；`miss` > 0 时附加强制输出格式。

        选项形状两种都认：`Session` 传的是 `{letter: {"pos":…, "text":…}}`，
        工具与测试里常写成 `{letter: "文本"}`（与 `extract._option_texts` 同口径）。
        """
        prompt = (getattr(self.cfg, "prompt", "") or "").strip()
        option_lines = "\n".join(
            "%s. %s" % (letter, _option_text(info))
            for letter, info in options.items())
        parts = [part for part in (prompt, str(question_text or "").strip(),
                                   option_lines) if part]
        if miss:
            parts.append(AI_RETRY_TIP)
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # 发送 / 等待
    # ------------------------------------------------------------------
    def _ensure_idle(self):
        """上一轮还在生成就先等它结束；返回发送前的最后一帧 probe。

        返回 None 表示被要求停止。这一帧同时充当“有没有新回复”的基线：
        它的 `count`（页面上已经几条助手消息）比文本可靠——相邻两题答案
        都是 A 时，新回复的文本与上一题一模一样，只有条数会多一条。
        """
        if self._should_stop():
            return None
        probe = self._probe_once()
        if not probe.has_stop:
            return probe
        self._log("页面仍在生成上一轮回答，先等它结束再发题…")
        status, _text = self._make_waiter(_IdleProbe(self)).run()
        if status == STOPPED:
            return None
        if status == STABLE:
            self._log("上一轮已结束，继续发题。")
        else:
            self._log("等上一轮超过上限，仍按当前状态发题。")
        return self._probe_once()

    def _wait_started(self, baseline, baseline_count=0):
        """短暂轮询"新回复是否开始"；只是为了让日志更好读，不改变判定。"""
        deadline = self._now() + STARTED_TIMEOUT_S
        for _ in range(STARTED_POLL_CAP):
            if self._now() >= deadline or self._should_stop():
                break
            probe = self._probe_once()
            if (probe.has_stop or probe.count > baseline_count
                    or (probe.text and probe.text != baseline)):
                self._log("页面已开始回应，等待生成结束…")
                return True
            if self._sleep(STARTED_POLL_S):
                return False
        self._log("页面还没开始回应，继续按稳定判定盯着。")
        return False

    def _still_generating(self):
        """复查页面是否真的还在生成：超时又没新文本时，据此决定要不要宽限。"""
        return self._probe_once().has_stop

    def _make_waiter(self, probe):
        return AnswerWaiter(
            probe, clock=self._clock, sleep=self._sleep,
            poll_s=POLL_S, stable_polls=STABLE_POLLS,
            timeout_s=self._timeout_s(), should_stop=self._should_stop,
            log=self._log)

    def _timeout_s(self):
        """等待上限。

        自动模式（`delay_auto`）给 `AUTO_AI_WAIT_S`：稳定判定本来就是一看见
        停笔就返回，这个数字只是“最久等多久”，给宽一点反而更少误判成超时。
        手动模式照旧吃参数页的 `ai_wait_ms`（手改成 0 也给 3s）。
        """
        if getattr(self.cfg, "delay_auto", False):
            return AUTO_AI_WAIT_S
        try:
            seconds = int(getattr(self.cfg, "ai_wait_ms", 15000)) / 1000.0
        except (TypeError, ValueError):
            seconds = 15.0
        return max(MIN_TIMEOUT_S, seconds)

    # ------------------------------------------------------------------
    # 提取
    # ------------------------------------------------------------------
    def _extract(self, question_text, options, status, reply, waited):
        multi = looks_multi(question_text)
        letters = extract_answer(reply, options, multi=multi)
        if letters:
            self._log("内置浏览器提取到答案：%s（等待 %.1fs，%s）"
                      % (letters, waited,
                         "稳定" if status == STABLE else "到上限，按部分结果"))
            return letters
        head = " ".join(str(reply or "").split())[:200]
        self._log("内置浏览器的回复里没有可用答案（等待 %.1fs）：%s"
                  % (waited, head or "（空回复）"))
        return None

    # ------------------------------------------------------------------
    # 与 browser 的四件小事（都做了兜底，绝不让异常穿出去）
    # ------------------------------------------------------------------
    def _probe_once(self):
        try:
            probe = self.browser.probe()
        except Exception as e:                      # noqa: BLE001
            self._log("页面轮询出错，按仍在生成处理：%s" % e)
            return Probe(has_stop=True, text="", send_enabled=False)
        if not isinstance(probe, Probe):
            return Probe(has_stop=True, text="", send_enabled=False)
        return probe

    def _reply_text(self):
        try:
            text = self.browser.read_reply()
        except Exception as e:                      # noqa: BLE001
            self._log("读取页面上一条回复失败：%s" % e)
            return ""
        return text if isinstance(text, str) else ""

    def _send(self, text):
        try:
            result = self.browser.send_text(text)
        except Exception as e:                      # noqa: BLE001
            self._log("内置浏览器发送异常：%s" % e)
            return ""
        return result if isinstance(result, str) else ""

    # ------------------------------------------------------------------
    # 小工具
    # ------------------------------------------------------------------
    def _now(self):
        return self._clock() if self._clock is not None else time.monotonic()

    def _log(self, message):
        if self._log_fn is not None:
            self._log_fn(message)
            return
        emit(self._hooks, "on_log", message)

    def _stop_run(self, message):
        """“再试也没用”的错：通知外壳停机；外壳没接就只记日志。"""
        if self._fatal is None:
            return
        try:
            self._fatal(message)
        except Exception:                           # noqa: BLE001 —— 不停机也要能收尾
            pass


# ---------------------------------------------------------------------------
# 简答题（S22）：同一套“发、等、读”，要的却是一段文字
# ---------------------------------------------------------------------------
# App 的输入框不是作文本用的：AI 在 50 字内答完就够，读到长答案时截到 80 字，
# 优先在句号/分号处断开，别把一句话劈成两半
ESSAY_MAX_CHARS = 80
_ESSAY_FENCE_RE = re.compile(r"```[A-Za-z0-9+#._-]*\n?(.*?)```", re.S)
_ESSAY_PREFIX_RE = re.compile(r"^\s*(?:答案|回答|答|简答)\s*[:：]\s*")
# AI 习惯在答案后面补一段“解析：…”，那不是要粘进答题框的内容
_ESSAY_TAIL_RE = re.compile(r"\n\s*(?:解析|解释|说明|理由|备注)\s*[:：]")
_ESSAY_STRIP = " \t-*•>#"


def clean_essay(text, max_chars=ESSAY_MAX_CHARS):
    """AI 回复 → 能直接粘进聊天框的一行答案。

    真机上 AI 会带 markdown 粗体、代码围栏、列表符号，偶尔还先来一句
    “答案：”或补一段“解析：”。聊天框是单行 textarea，换行会被吞掉，
    所以这里压成一行、去掉格式、剥掉套话，再按字数截断。
    """
    out = _ESSAY_FENCE_RE.sub(lambda match: match.group(1), text or "")
    out = _ESSAY_TAIL_RE.split(out, 1)[0]
    out = out.replace("**", "").replace("`", "")
    lines = [line.strip(_ESSAY_STRIP) for line in out.splitlines()]
    out = " ".join(part for part in lines if part)
    out = _ESSAY_PREFIX_RE.sub("", out).strip()
    out = re.sub(r"\s+", " ", out).strip()
    try:
        limit = int(max_chars or 0)
    except (TypeError, ValueError):
        limit = ESSAY_MAX_CHARS
    if limit > 0 and len(out) > limit:
        cut = out[:limit]
        for mark in "。；！？.;":
            at = cut.rfind(mark)
            if at >= limit // 2:
                cut = cut[:at + 1]
                break
        out = cut.strip()
    return out


class EssayAnswerSource(BrowserAnswerSource):
    """简答题的答案来源：同一个内置浏览器，答案要的是一段文字。

    与选择题那条的差别只在两头：发出去的题面用 `essay_prompt`（“这是简答题，
    50 字内直接回答”），收回来的回复交给 `clean_essay()` 压成一行。中间的
    “等上一轮结束 / 别把旧回复当新回复 / 发不出去就停机”全部继承父类——
    这些坑与题型无关，选择题真机踩过的，简答题一样会踩。
    """

    def __call__(self, question_text, options=None, miss=0):
        """问一次内置浏览器；读不到返回 None（上层跳过本题）。"""
        if self._should_stop():
            return None
        before = self._ensure_idle()
        if before is None:
            return None

        baseline = self._reply_text()
        result = self._send(self._compose_essay(question_text))
        if not pagejs.send_ok(result):
            hint = ("登录态可能已失效，请到“AI 网页”页登录后再跑。"
                    if result == pagejs.NO_SEND else "")
            self._log("内置浏览器没能发出简答题（%s），本题跳过。%s"
                      % (pagejs.describe(result), hint))
            if result == pagejs.NO_SEND:
                self._stop_run("内置浏览器发不出简答题（点了发送键但输入框里的字"
                               "没被收走），本次任务已停止。请到“AI 网页”页确认"
                               "已登录、且页面上能手动把题发出去。")
            return None

        self._wait_started(baseline, before.count)
        started = self._now()
        fresh = _FreshProbe(self, baseline, letters=(), now=self._now,
                            count=before.count, msg_id=before.msg_id,
                            placeholder_len=0)
        status, reply = self._make_waiter(fresh).run()
        grace = 0
        while (status == TIMEOUT and not fresh.changed
               and grace < GRACE_ROUNDS and self._still_generating()):
            grace += 1
            self._log("等了 %.0fs 页面还在生成（一个新字都没吐），再宽限 %.0fs…"
                      % (self._now() - started, self._timeout_s()))
            status, reply = self._make_waiter(fresh).run()
        waited = self._now() - started
        if status == STOPPED:
            return None
        if baseline and not fresh.changed:
            self._log("没等到新回复（页面上还是上一题的答案），本题跳过。")
            return None
        answer = clean_essay(reply)
        if not answer:
            head = " ".join(str(reply or "").split())[:200]
            self._log("内置浏览器的回复里没有可用的文字答案（等待 %.1fs）：%s"
                      % (waited, head or "（空回复）"))
            return None
        self._log("简答题答案：%s（等待 %.1fs，%s）"
                  % (answer, waited,
                     "稳定" if status == STABLE else "到上限，按部分结果"))
        return answer

    def _compose_essay(self, question_text):
        """简答的题面：简答专用的 prompt + 题干（不带选项行）。"""
        prompt = (getattr(self.cfg, "essay_prompt", "")
                  or DEFAULT_ESSAY_PROMPT).strip()
        question = str(question_text or "").strip()
        return "\n".join(part for part in (prompt, question) if part)
