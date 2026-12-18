# -*- coding: utf-8 -*-
"""简答题（风险传导陪练）的答题流程（V4 S22）。

陪练页是 H5 聊天页（`#/fxcdpl/chat`），和选择题的答题页不是一套东西：没有
题型标签、没有 `1/5`、没有可点的选项，只有一颗「下一题」和底部输入区。
所以这一页完全走 CDP：

    读状态 → 切文字模式 → 写 textarea → 点发送 → 等解析 → 点下一题

每一步的判据都来自 2026-12-09 的真机探针（`_build/_essay_probe/step1~9`）：

1. **题干逐字出现**：`has_next`（右下角「下一题」出现）且 `gen`（「停止生成」
   消失）才算加载完——只看“有字”会把半截题干拿去做答；
2. **默认是语音模式**：底部是「按住说话」，右侧那颗按钮是键盘图标；点一下
   才出现 `textarea.van-field__control`。换题后文字模式保持，不必每题都点；
3. **写中文不用输入法**：`HTMLTextAreaElement.prototype.value` 的 setter +
   `input`/`change` 事件，van-field 认这条路径（真机写入后图标从麦克风变成
   发送键）；直接改 `el.value` 页面不认；
4. **发送键就是右侧那颗 `.cyui-action-btn`**（灌字后才可用），点完看输入框
   是否被清空——清空才是真的发出去了；
5. **解析也是逐字弹出**：同样以「下一题」重新出现 + 「停止生成」消失为结束，
   再加上「得分」已经出现（否则停下来的可能是“还没开始作答”的那一帧）；
6. 点「下一题」后旧题气泡还留在列表里，所以**永远取文档序里最后一个以
   「题目」开头的段落**。探针最初取“最长”，新题比旧题短时会一直取到旧题，
   把新题误判成超时（`step9_round.py` 就是这样超时的，截图证明新题其实已到）。
7. **服务端报错要点重试**：请求没响应时，用户气泡下面会挂「服务出错，请重试」
   和一颗小按钮（`.erro img`）——点它就是重新发一次这条答案。真机取证
   （2026-12-16，K80）：点完 1.2s 出现「停止生成」，6.7s 出「得分」、错误
   提示消失；错误挂着时「下一题」不会出现，干等只会超时。`_watch` 轮询时
   看见它就去点，最多点 `ERROR_RETRIES` 次。

`answerer(question) -> str` 由外壳注入（简答题必须走内置浏览器的文本答案，
见 `core/answer/source.py` 的 `EssayAnswerSource`）；本模块不碰键盘、不碰
剪贴板，也不截图——截图与落盘归 `Session`。
"""

import json
import re
import time

# 题干/解析气泡里的固定标记；`[题目]：` 是页面自己加的，发给 AI 前擦掉
QUESTION_PREFIX_RE = re.compile(r"^\s*[\[【]?\s*题目\s*[\]】]?\s*[:：]\s*")

# 轮询间隔：CDP 一次往返 20~40ms，0.4s 足够密，又不会把手机拖慢
POLL_S = 0.4
# 题干加载 / 解析生成各自的等待上限（真机：题干 0.4~4.2s，解析 2.6~7.3s）
READY_TIMEOUT_S = 60.0
DONE_TIMEOUT_S = 120.0
NEXT_TIMEOUT_S = 40.0
# 点键盘切文字模式后等输入框出现；写答案后等 value 落定
TEXT_MODE_TIMEOUT_S = 8.0
# 点发送后等输入框被清空：前端本地动作，3s 很宽松
SEND_TIMEOUT_S = 3.0
# 无焦点写入后等 value 落定：一次本地事件，2s 足够；没有就走 focus 兜底
FILL_TIMEOUT_S = 2.0
# 点「下一题」最多补点几次（按钮偶尔在解析刚结束那一拍还没挂上事件）
NEXT_CLICKS = 3
# 服务端报错时点它后面那颗重试按钮（同一条答案重新发一次）：
# 同一题最多点几次、点完等页面接上的上限
ERROR_RETRIES = 3
RETRY_TAKE_S = 5.0

# 一次把这一页要看的东西全读回来。题目段落取**文档序最后一个**：新消息追加在
# 后面，历史气泡（旧的「[题目]：…」）一直留着，取最长/取第一个都会拿到旧题。
JS_STATE = r"""
(function () {
  var body = (document.body.innerText || '').replace(/\s+/g, ' ');
  var q = '';
  var parts = document.querySelectorAll('p, h4');
  for (var i = 0; i < parts.length; i++) {
    var t = (parts[i].textContent || '').replace(/\s+/g, ' ').trim();
    if (!/^[\[【]?\s*题目\s*[\]】]?\s*[:：]/.test(t)) continue;
    var r = parts[i].getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    q = t;
  }
  var ta = null, all = document.querySelectorAll('textarea');
  for (var j = 0; j < all.length; j++) {
    var tr = all[j].getBoundingClientRect();
    if (tr.width > 0 && tr.height > 0) { ta = all[j]; break; }
  }
  // 服务端报错只认最后一条消息上的 .erro 提示框：历史里旧报错
  // 节点一直是隐藏的（rect 为 0），而解析正文里也可能出现“重试”二字。
  var err = false;
  var turns = document.querySelectorAll('.conts');
  if (turns.length) {
    var es = turns[turns.length - 1].querySelectorAll('.erro');
    for (var e = 0; e < es.length; e++) {
      var er = es[e].getBoundingClientRect();
      if (er.width > 0 && er.height > 0) { err = true; break; }
    }
  }
  return JSON.stringify({
    route: location.hash,
    q: q,
    has_next: body.indexOf('下一题') >= 0,
    gen: body.indexOf('停止生成') >= 0,
    voice: body.indexOf('按住说话') >= 0,
    score: body.indexOf('得分') >= 0,
    err: err,
    ta_visible: !!ta,
    ta: ta ? ta.value : null
  });
})()
"""

# 服务端报错时用户气泡里的「服务出错，请重试」后面那颗小按钮（img）：点它 = 把
# 这条答案重新发一次。
JS_RETRY = r"""
(function () {
  var turns = document.querySelectorAll('.conts');
  if (!turns.length) return JSON.stringify({ok: false, reason: '找不到消息列表'});
  var es = turns[turns.length - 1].querySelectorAll('.erro');
  for (var i = 0; i < es.length; i++) {
    var r = es[i].getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    var img = es[i].querySelector('img');
    if (!img) return JSON.stringify({ok: false, reason: '服务出错提示里没有重试按钮'});
    img.click();
    return JSON.stringify({ok: true});
  }
  return JSON.stringify({ok: false, reason: '没有可见的「服务出错，请重试」'});
})()
"""

# 底部右侧那颗按钮：语音模式下是键盘图标，文字模式下是发送键
JS_ACTION = r"""
(function () {
  var btn = document.querySelector('.cyui-chat-inputbox-btns .cyui-action-btn');
  if (!btn) return JSON.stringify({ok: false, reason: '没有右侧按钮'});
  var r = btn.getBoundingClientRect();
  if (r.width <= 0 || r.height <= 0) {
    return JSON.stringify({ok: false, reason: '按钮不可见'});
  }
  btn.click();
  return JSON.stringify({ok: true});
})()
"""

# 写中文不用输入法：走 prototype 的 setter + input/change，van-field 才认
JS_FILL = r"""
(function (text) {
  var all = document.querySelectorAll('textarea'), ta = null;
  for (var i = 0; i < all.length; i++) {
    var r = all[i].getBoundingClientRect();
    if (r.width > 0 && r.height > 0) { ta = all[i]; break; }
  }
  if (!ta) return JSON.stringify({ok: false, reason: '没有可见的输入框'});
  var setter = Object.getOwnPropertyDescriptor(
      window.HTMLTextAreaElement.prototype, 'value').set;
  setter.call(ta, text);
  ta.dispatchEvent(new Event('input', {bubbles: true}));
  ta.dispatchEvent(new Event('change', {bubbles: true}));
  return JSON.stringify({ok: true, value: ta.value});
})
"""

# 收焦点：切到文字模式那一下，H5 会自己 focus 输入框，安卓随之顶起软键盘
# ——屏幕下半截被盖住，看着像卡住，也让「下一题」滚到视口外（S22.1）。
JS_BLUR = r"""
(function () {
  var el = document.activeElement;
  var had = !!(el && el !== document.body);
  if (el && el.blur) el.blur();
  return JSON.stringify({ok: true, had: had});
})()
"""

# 兜底：少数页面只认“有焦点时敲进去的字”（无焦点的值被受控组件还原成空）
JS_FOCUS = r"""
(function () {
  var all = document.querySelectorAll('textarea'), ta = null;
  for (var i = 0; i < all.length; i++) {
    var r = all[i].getBoundingClientRect();
    if (r.width > 0 && r.height > 0) { ta = all[i]; break; }
  }
  if (!ta) return JSON.stringify({ok: false, reason: '没有可见的输入框'});
  ta.focus();
  return JSON.stringify({ok: true});
})()
"""

JS_NEXT = r"""
(function () {
  var els = document.querySelectorAll('.item.right, div, span');
  for (var i = 0; i < els.length; i++) {
    var t = (els[i].textContent || '').replace(/\s+/g, '').trim();
    if (t !== '下一题') continue;
    var r = els[i].getBoundingClientRect();
    if (r.width > 0 && r.height > 0) {
      els[i].click();
      return JSON.stringify({ok: true});
    }
  }
  return JSON.stringify({ok: false, reason: '没有可点的「下一题」'});
})()
"""


def _default_sleep(seconds):
    """未注入 sleep 时的默认实现（注入的 sleep 返回 True 表示被要求停止）。"""
    time.sleep(seconds)
    return False


class EssayRunner(object):
    """一题一题地答简答题：`run_one()` 成功返回 `(题干, 答案)`。"""

    def __init__(self, cdp, answerer, log=None, sleep=None, should_stop=None,
                 clock=None, poll_s=POLL_S, ready_timeout=READY_TIMEOUT_S,
                 done_timeout=DONE_TIMEOUT_S, next_timeout=NEXT_TIMEOUT_S):
        self.cdp = cdp
        self.answerer = answerer
        self._log_fn = log
        self._sleep = sleep or _default_sleep
        self._should_stop = should_stop or (lambda: False)
        self._clock = clock or time.monotonic
        self.poll_s = poll_s
        self.ready_timeout = ready_timeout
        self.done_timeout = done_timeout
        self.next_timeout = next_timeout
        # 上一题的题干：下一轮若还看到同一句，说明「下一题」没点动，
        # 先补点一次——绝不在同一道题上再发一次答案
        self._answered = ""

    # ------------------------------------------------------------------
    # 入口
    # ------------------------------------------------------------------
    def run_one(self):
        """答一题；返回 `(题干, 答案)`，任何一步没成返回 None。"""
        state, retried = self._wait_ready()
        if state is None:
            return None
        if retried and state["q"]:
            # 进来时上一条答案还挂着「服务出错，请重试」，刚才点重试把它答出来了：
            # 这题已经答过，别把同一题再答一遍，直接翻到下一题
            self._answered = state["q"]
        if self._answered and state["q"] == self._answered:
            state = self._advance(self._answered)
            if state is None:
                return None
        if not self._ensure_text_mode(state):
            return None
        question = QUESTION_PREFIX_RE.sub("", state["q"]).strip()
        self._log("简答题：%s" % (question[:80] or "（题干为空）"))
        answer = self._ask(question)
        if not answer:
            return None
        if not self._fill(answer):
            return None
        if not self._send():
            return None
        if not self._wait_done(state["q"]):
            return None
        # 记下这一题：即使「下一题」点不动，下一轮也不会重复作答
        self._answered = state["q"]
        self._advance(self._answered)
        return question, answer

    # ------------------------------------------------------------------
    # 各步
    # ------------------------------------------------------------------
    def _wait_ready(self):
        """等题干加载完：有题、有「下一题」、没有「停止生成」。

        返回 `(状态, 是否点过重试)`：进来时上一条答案还挂着「服务出错，请重试」
        的话会先点重试把它答出来（见 `_watch`），调用方据此跳过同一道题。
        """
        return self._watch(
            lambda s: bool(s["q"]) and s["has_next"] and not s["gen"],
            self.ready_timeout, "题干加载完成")

    def _ensure_text_mode(self, state):
        """语音模式下先点键盘图标；文字模式换题后保持，不必每题都点。"""
        if state.get("ta_visible"):
            return True
        if not state.get("voice"):
            self._log("简答题：页面上既没有输入框也没有「按住说话」，"
                      "可能还没加载完，本题先跳过。")
            return False
        self._log("简答题：当前是语音模式，点键盘图标切到文字输入。")
        reply = self._eval(JS_ACTION)
        if not reply or not reply.get("ok"):
            self._log("简答题：没点到切换文字的按钮（%s）。"
                      % ((reply or {}).get("reason") or "无回值"))
            return False
        state = self._wait(lambda s: bool(s["ta_visible"]),
                           TEXT_MODE_TIMEOUT_S, "文字输入框")
        if state is None:
            return False
        # 刚才那一下点击让页面自己 focus 了输入框，软键盘正在顶起来：立刻收掉
        self._blur()
        return True

    def _ask(self, question):
        """问 AI；答案来源不可用或给空答案时返回空串。"""
        if self.answerer is None:
            self._log("简答题：没有可用的 AI 答案来源，本题跳过。")
            return ""
        try:
            answer = self.answerer(question)
        except Exception as e:                    # noqa: BLE001 —— 不拦答题
            self._log("简答题：取答案失败：%s" % e)
            return ""
        text = (answer or "").strip()
        if not text:
            self._log("简答题：AI 没给出可用的文字答案，本题跳过。")
        return text

    def _fill(self, text):
        """把答案写进输入框，并确认 value 真的落定。

        写入**不抢焦点**（S22.1）：焦点在输入框上时安卓会把软键盘顶起来，
        答题画面下半截被盖住。真机上 van-field 只认 input/change 事件，不要求
        焦点；万一某版页面把无焦点的值还原成空，再 focus 重写一次兜底。
        """
        self._blur()
        reply = self._eval("(%s)(%s)" % (
            JS_FILL, json.dumps(text, ensure_ascii=False)))
        if not reply or not reply.get("ok"):
            self._log("简答题：答案没能写进输入框（%s）。"
                      % ((reply or {}).get("reason") or "无回值"))
            return False
        state = self._wait(
            lambda s: (s.get("ta") or "").strip() == text,
            FILL_TIMEOUT_S, "答案写入输入框")
        if state is None:
            self._log("简答题：没焦点时写不进去，focus 之后重写一次。")
            self._eval(JS_FOCUS)
            reply = self._eval("(%s)(%s)" % (
                JS_FILL, json.dumps(text, ensure_ascii=False)))
            if not reply or not reply.get("ok"):
                return False
            state = self._wait(
                lambda s: (s.get("ta") or "").strip() == text,
                TEXT_MODE_TIMEOUT_S, "答案写入输入框")
            if state is None:
                return False
        self._log("简答题：答案已写入输入框（%d 字）。" % len(text))
        return True

    def _blur(self):
        """把页面自己抢的焦点收掉（键盘随之收起）；失败不拦答题。"""
        reply = self._eval(JS_BLUR)
        if reply and reply.get("had"):
            self._log("简答题：收掉输入框上的焦点，软键盘不占屏。")

    def _send(self):
        """点发送键；输入框被清空才算真的发出去了。"""
        reply = self._eval(JS_ACTION)
        if not reply or not reply.get("ok"):
            self._log("简答题：没点到发送键（%s）。"
                      % ((reply or {}).get("reason") or "无回值"))
            return False
        state = self._wait(lambda s: not (s.get("ta") or "").strip(),
                           SEND_TIMEOUT_S, "发送后输入框清空")
        return state is not None

    def _wait_done(self, question):
        """等解析生成完：题干没变、「下一题」回来、「停止生成」没了、「得分」在。

        服务端没响应时，气泡下面会出现「服务出错，请重试」和一颗小按钮——点它
        就是重新发一次这条答案；`_watch` 会把这个错误接住（最多点
        `ERROR_RETRIES` 次）。
        """
        state, _retried = self._watch(
            lambda s: (s["q"] == question and s["has_next"]
                       and not s["gen"] and s["score"]),
            self.done_timeout, "解析完成")
        return state is not None

    def _advance(self, skip):
        """点「下一题」并等新题就绪；返回新题状态，失败返回 None。

        失败不当成“这一题没答完”：`run_one` 已经返回成功，下一轮进来看到
        同一句题干会再补点一次（`_answered` 就是为此留的）。
        """
        for index in range(NEXT_CLICKS):
            if self._should_stop():
                return None
            reply = self._eval(JS_NEXT)
            if not reply or not reply.get("ok"):
                self._log("简答题：没找到可点的「下一题」。")
                return None
            state = self._wait(
                lambda s: (bool(s["q"]) and s["q"] != skip
                           and s["has_next"] and not s["gen"]),
                self.next_timeout, "下一题加载")
            if state is not None:
                return state
            if self._should_stop():
                return None
            if index + 1 < NEXT_CLICKS:
                self._log("简答题：点了「下一题」但新题没出来，再点一次…")
        return None

    # ------------------------------------------------------------------
    # 与 CDP / 时间
    # ------------------------------------------------------------------
    def _state(self):
        reply = self._eval(JS_STATE)
        return reply if isinstance(reply, dict) else None

    def _eval(self, script):
        """跑一段 JS 并解成 dict；CDP 不通只记日志、返回 None。"""
        try:
            raw = self.cdp.evaluate(script)
        except Exception as e:                    # noqa: BLE001 —— 断连也要能收尾
            self._log("简答题：CDP 读取失败：%s" % e)
            return None
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None

    def _watch(self, predicate, timeout, label):
        """轮询到 `predicate(状态)` 为真；期间看见服务端报错就点重试。

        返回 `(状态, 是否重试过)`；超时、被要求停止、重试用尽都返回
        `(None, 是否重试过)`。重试之后等待时钟重新计起——重发以后解析得从头等。
        """
        started = self._clock()
        retries = 0
        while True:
            if self._should_stop():
                return None, retries > 0
            state = self._state()
            if state is not None and predicate(state):
                self._log("简答题：%s（%.1fs）。"
                          % (label, self._clock() - started))
                return state, retries > 0
            if (state is not None and state.get("err") and not state.get("gen")):
                if retries >= ERROR_RETRIES:
                    self._log("简答题：服务端一直「服务出错，请重试」，"
                              "点了 %d 次重试仍未恢复。" % retries)
                    return None, True
                retries += 1
                self._log("简答题：服务端报「服务出错，请重试」，"
                          "点重试按钮重新发送（第 %d/%d 次）。"
                          % (retries, ERROR_RETRIES))
                reply = self._eval(JS_RETRY)
                if not reply or not reply.get("ok"):
                    self._log("简答题：没点到重试按钮（%s）。"
                              % ((reply or {}).get("reason") or "无回值"))
                    return None, True
                self._wait_taken()
                started = self._clock()
                continue
            if self._clock() - started >= timeout:
                break
            if self._sleep(self.poll_s):
                return None, retries > 0
        self._log("简答题：等「%s」超时（%.0fs）。" % (label, timeout))
        return None, retries > 0

    def _wait_taken(self, timeout=RETRY_TAKE_S):
        """点完重试后等页面接上：错误提示消失，或者开始生成（「停止生成」）。

        真机上点下去到错误消失约 1.2s；不先等它接上就继续轮询，会看见同一块
        错误提示还在，连续点好几下——那等于把同一条答案重复发好几遍。
        """
        started = self._clock()
        while True:
            if self._should_stop():
                return False
            state = self._state()
            if state is not None and (state.get("gen") or not state.get("err")):
                return True
            if self._clock() - started >= timeout:
                return False
            if self._sleep(self.poll_s):
                return False

    def _wait(self, predicate, timeout, label):
        """轮询直到 `predicate(状态)` 为真；超时/被要求停止返回 None。"""
        started = self._clock()
        while True:
            if self._should_stop():
                return None
            state = self._state()
            if state is not None and predicate(state):
                self._log("简答题：%s（%.1fs）。"
                          % (label, self._clock() - started))
                return state
            if self._clock() - started >= timeout:
                break
            if self._sleep(self.poll_s):
                return None
        self._log("简答题：等「%s」超时（%.0fs）。" % (label, timeout))
        return None

    def _log(self, message):
        if self._log_fn is not None:
            self._log_fn(message)
