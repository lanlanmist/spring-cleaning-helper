# -*- coding: utf-8 -*-
"""页面稳定判定（V4 S6a）：把"固定等 15 秒"换成"看到不动了就走"。

Tk 时代只能靠固定延时 + OCR 重试猜 AI 想完了没有（`AI_ANSWER_RETRY_S`
再等 15 秒）。内置浏览器能直接问页面三件事，于是可以按事实判：

- `has_stop`：停止键还在不在。生成中时几乎所有站点都会给出停止键；
- `text`：最后一条助手消息的文本，长度还在涨就是还在写；
- `send_enabled`：发送键回到可用，说明这一轮真的结束了。

**稳定** = 无停止键 + 发送键可用 + 文本长度连续 `stable_polls` 次不变
（默认 2 次比较、轮询 0.3s，等于 0.6s 静默窗口），且已过最短等待
`min_wait_s`（防首包没到就判完成）。

判定函数不碰 Qt：`probe` 由调用方注入，测试拿一串 `Probe` 就能把
"越写越长 → 停顿 → 又续写 → 结束"摆出来，不用等真的 AI。
"""

import time

# 默认值对应 docs/V4_PLAN.md 的 S6 一节
POLL_S = 0.3          # 轮询间隔
MIN_WAIT_S = 0.8      # 最短等待，防首包未到
STABLE_POLLS = 2      # 连续几次"长度不变"算稳定（2 次 = 0.6s 静默）
TIMEOUT_S = 20.0      # 硬上限，超时按"部分结果"交给提取规则

STABLE = "stable"
TIMEOUT = "timeout"
STOPPED = "stopped"


class Probe:
    """一次轮询看到的事。字段顺序即位置参数顺序，测试里写起来短。

    `count` 是页面上助手消息的条数（2026-11-27 整组回归后加的）：相邻两题
    答案一样时，新回复的文本与上一题完全相同，只有条数记得住"又多了一条"。
    不认识这个字段的站点/测试给默认 0 就行。

    `msg_id` 是最后一条助手消息的站点内部编号（2026-12-01 加的）：豆包会把
    老节点摘掉，条数到第 4 条就不涨了，那时"文本相同 + 条数相同"又分不出
    新回复——而每条消息的 `data-message-id` 是唯一的，新回复一定换个值。
    站点不给这个属性时是空串，判定退回条数/文本。
    """

    __slots__ = ("has_stop", "text", "send_enabled", "count", "msg_id")

    def __init__(self, has_stop=False, text="", send_enabled=True, count=0,
                 msg_id=""):
        self.has_stop = bool(has_stop)
        self.text = str(text or "")
        self.send_enabled = bool(send_enabled)
        try:
            self.count = max(0, int(count or 0))
        except (TypeError, ValueError):
            self.count = 0
        self.msg_id = str(msg_id or "")

    def __repr__(self):
        return "Probe(has_stop=%r, len=%d, send=%r, count=%d, id=%r)" % (
            self.has_stop, len(self.text), self.send_enabled, self.count,
            self.msg_id)



def _default_sleep(seconds):
    time.sleep(seconds)
    return False


class AnswerWaiter:
    """轮询页面直到"稳定 / 超时 / 被要求停止"。

    probe      : probe() -> Probe，读一次页面（S6b 里是 runJavaScript）
    sleep      : sleep(seconds) -> True 表示被要求停止；与项目其余部分同约定
    should_stop: should_stop() -> bool
    log        : log(message)，只记轮询异常——正常路径一句话都不刷屏
    """

    def __init__(self, probe, clock=None, sleep=None, poll_s=POLL_S,
                 min_wait_s=MIN_WAIT_S, stable_polls=STABLE_POLLS,
                 timeout_s=TIMEOUT_S, should_stop=None, log=None):
        self._probe = probe
        self._clock = clock or time.monotonic
        self._sleep = sleep or _default_sleep
        self._poll = float(poll_s)
        self._min_wait = float(min_wait_s)
        self._stable_polls = max(1, int(stable_polls))
        self._timeout = float(timeout_s)
        self._should_stop = should_stop or (lambda: False)
        self._log = log or (lambda message: None)

    def run(self):
        """返回 `(status, text)`。

        status 为 `"stable"` 时 text 是最终回复；`"timeout"` 时是最后一帧
        看到的**部分**文本（上层照常交给提取规则，读不出来才换问法）；
        `"stopped"` 表示被用户叫停，别再读。
        """
        started = self._clock()
        streak = 0
        last_len = None
        text = ""
        while True:
            if self._should_stop():
                return STOPPED, text
            try:
                probe = self._probe()
            except Exception as e:                    # noqa: BLE001
                # 页面导航中断、JS 执行失败：当作"仍在生成"，别误判稳定
                self._log("页面轮询出错，按仍在生成处理：%s" % e)
                probe = Probe(has_stop=True, text=text, send_enabled=False)

            text = probe.text
            settled = (not probe.has_stop) and probe.send_enabled
            if settled and last_len is not None and len(text) == last_len:
                streak += 1
            else:
                streak = 0

            elapsed = self._clock() - started
            if elapsed >= self._min_wait and streak >= self._stable_polls:
                return STABLE, text
            if elapsed >= self._timeout:
                return TIMEOUT, text

            last_len = len(text)
            if self._sleep(self._poll):
                return STOPPED, text
