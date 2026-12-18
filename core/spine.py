# -*- coding: utf-8 -*-
"""超能模式的执行链（V4 S7.2）：从桌面点进答题页。

`core/supermode.py` 只回答“这一屏上有什么”，本模块负责“那就点一下，然后
等它稳住，再看下一屏”。四件事：

- `current_package()`：从 `dumpsys window` 的 `mCurrentFocus` 反查前台包名
  （`com.jnbank.jnsg/com.jnbank.jnsg.activity.page.LoadZipActivity` 这种形态）；
- `launch_app()`：有 Activity 名就 `am start -n pkg/activity`，只知道包名就用
  `monkey -p pkg -c android.intent.category.LAUNCHER 1`（monkey 不需要 Activity
  名，比猜一个更稳）；
- `wait_stable()`：点完一步不能立刻截图——过渡帧上什么都没有。连拍两帧比
  dHash（`core.supermode.is_stable`），距离够小就算稳住；超时就放弃这一屏；
- `tap_text()` / `walk()`：找词 → 点中心 → 等稳定；找不到就下滚两屏再找，
  还没找到就滚回原处（下次进来不会停在半截页面）。

为什么“滚回原处”要写：实机首页是竖向长列表，滚下去找过之后页面不在原位，
下一步的“最靠上命中”规则就会把命中锁到滚过之后的位置，越跑越偏。滚回是
把状态还原，不是多此一举。

本模块与 `core.session` 不互相 import：答题仍由 Session 负责，Spine 只把人
送到答题页。
"""

import re
import time

from adb_service import AdbError
from core import popup
from core import supermode as sm
from core.hooks import NULL_HOOKS, emit
from core.vision import engine_ocr

STABLE_TIMEOUT_S = 6.0        # 等页面稳定最多 6 秒（计划里定死的上限）
STABLE_INTERVAL_S = 0.4       # 两帧间隔：截图约 0.3s，加 dHash 33ms
PAGE_TIMEOUT_S = 15.0         # 等“稳定 + 加载完”的总上限（含每轮 OCR）
SCROLL_TRIES = 2              # 找不到词时上/下各滚两屏
SCROLL_SETTLE_S = 0.6         # 滚完等惯性停下
BACK_MAX = 6                  # 回首页最多按 6 次返回
POPUP_TRIES = 2               # 启动后最多探几层插屏浮层（有的海报叠两层）
POPUP_SETTLE_S = 0.6          # 认出浮层后等它站住（入场动画期间点击会被吞）
POPUP_GONE_S = 3.0            # 点完关闭键后，等遮罩消失的上限
POPUP_GONE_INTERVAL_S = 0.4   # 等它消失时两帧的间隔

# 首页特征词：用来判断“已经在首页了吗”。别用会出现在二级页的词
# （「学习强行」「我的任务」在子页面标题里也有），「存贷款实况」只属于首页。
HOME_WORDS = ("存贷款实况", "待办事项")

FOCUS_RE = re.compile(r"mCurrentFocus=.*?(\S+/\S+?)[}\s]")
PACKAGE_RE = re.compile(r"([A-Za-z][\w.]*\.[A-Za-z][\w.]+)/\S+")


def parse_package(text):
    """从 `dumpsys window` 输出里取前台包名；取不到返回 None。"""
    for line in (text or "").splitlines():
        if "mCurrentFocus" not in line:
            continue
        match = PACKAGE_RE.search(line)
        if match:
            return match.group(1)
        match = FOCUS_RE.search(line)
        if match:
            return match.group(1).split("/")[0]
    return None


def parse_activity(text):
    """从 `dumpsys window` 输出里取前台 `pkg/activity` 全名。"""
    for line in (text or "").splitlines():
        if "mCurrentFocus" not in line:
            continue
        match = FOCUS_RE.search(line)
        if match:
            return match.group(1)
    return None


class Spine:
    """词语点击链：截图 → 找词 → 点 → 等稳定。"""

    def __init__(self, device, ocr=None, hooks=None, sleep=None, clock=None,
                 shell=None):
        self.device = device
        self.ocr = ocr if ocr is not None else engine_ocr
        self.hooks = hooks if hooks is not None else NULL_HOOKS
        self._sleep = sleep if sleep is not None else time.sleep
        self._clock = clock if clock is not None else time.monotonic
        self._shell = shell if shell is not None else self._default_shell

    # ------------------------------------------------------------------
    def _log(self, message):
        emit(self.hooks, "on_log", message)

    def _default_shell(self, args):
        """走 AdbService 的统一包装（超时会转成 AdbError）。"""
        adb = self.device.adb
        return adb._run(adb._device_args() + list(args))

    def shell(self, args):
        try:
            return self._shell(args)
        except AdbError as e:
            self._log("执行 adb %s 失败：%s" % (" ".join(args), e))
            return None

    # ------------------------------------------------------------------
    # 启动 App
    # ------------------------------------------------------------------
    def current_package(self):
        return parse_package(self.shell(["shell", "dumpsys", "window", "displays"]))

    def current_activity(self):
        return parse_activity(self.shell(["shell", "dumpsys", "window", "displays"]))

    def launch_app(self, package=None, activity=None):
        """把 App 调到前台；返回是否发出了启动命令（不代表页面已就绪）。"""
        pkg = package or self.current_package()
        if not pkg:
            self._log("读不到前台包名，也没有指定包名，无法启动 App。")
            return False
        if activity:
            full = activity if "/" in activity else "%s/%s" % (pkg, activity)
            self._log("启动 App：am start -n %s" % full)
            return self.shell(["shell", "am", "start", "-n", full]) is not None
        self._log("启动 App：monkey -p %s -c android.intent.category.LAUNCHER 1" % pkg)
        return self.shell(["shell", "monkey", "-p", pkg,
                           "-c", "android.intent.category.LAUNCHER", "1"]) is not None

    def open_app(self, package=None, activity=None, home_words=HOME_WORDS):
        """启动 App 并确保停在首页；回到首页返回 True。

        **启动不等于回首页**：实机上 `monkey` 只把 App 调到前台，不重置页面——
        上次停在「我的任务」，再启动还是那一页（S7.3 取证时就是这样，第 1 步
        「学习强行」直接找不到了）。所以启动之后统一走一遍 `go_home`。

        启动之后还要先探一次插屏浮层（S22.1）：冷启动会盖一张培训海报，
        它不响应返回键，又把首页特征词挡住——不点掉，`go_home` 会一路按
        6 次返回直退到桌面。`wait_page` / `go_home` 里也各挂了一道，因为
        广告不保证在启动那一刻就出现（真机日志里是十几秒后才盖上来的）。
        """
        if not self.launch_app(package, activity):
            return False
        self.wait_page()
        self.dismiss_popup()
        if self.go_home(home_words=home_words, package=package):
            return True
        # 兜底：万一返回键已经把 App 顶掉了，重新拉回前台再来一遍。
        if not self.launch_app(package, activity):
            return False
        self.wait_page()
        self.dismiss_popup()
        return self.go_home(home_words=home_words, package=package)

    def dismiss_popup(self, tries=POPUP_TRIES):
        """探插屏浮层的关闭键，认出来就点掉；返回是否点过。

        截图 → `core.popup` 找暗遮罩上的白色细圆环 → 点圆心 → 等它消失 →
        再探一次（有的海报关掉一层还有一层）。认不出来就原样返回，不点任何
        东西——聊天页、键盘、任务列表上的白图标都过不了那几道判据
        （`core/popup.py` 顶部有取值依据）。
        """
        tapped = False
        for _ in range(tries):
            frame = self.device.screencap()
            if frame is None:
                return tapped
            if not self._dismiss_on(frame):
                return tapped
            tapped = True
        return tapped

    def _dismiss_on(self, frame):
        """这一帧上有插屏关闭键就点掉；点过返回 True（调用方该重新看一屏）。

        单独拎出来是为了能挂到**任何已经拿到帧**的地方（`wait_page`、`go_home`）：
        真机取证（2026-12-10 `logs/run_20261210_093252.log`）里广告不是启动那
        一刻出现，而是启动十几秒后、导航第一步正等页面时才盖上来——只在
        `open_app` 里探一次会漏掉，然后整轮卡在「找不到学习强行」。
        """
        if frame is None:
            return False
        spot = popup.find_close_button(frame)
        if spot is None:
            return False
        # 海报是带着入场动画盖下来的：环的白像素一出现判据就命中了，那一刻按钮
        # 往往还没接上点击（K80 真机上这一下被吞掉，白点一次）。等它站住，在新
        # 抓的一帧上重新定位再点。
        self._sleep(POPUP_SETTLE_S)
        frame = self.device.screencap()
        spot = popup.find_close_button(frame) if frame is not None else None
        if spot is None:            # 自己退掉了，什么也不用点
            return False
        self._log("认出一层盖住首页的浮层，点它的关闭键：(%.0f, %.0f)"
                  % (spot[0], spot[1]))
        if not self.device.tap(spot, "关闭浮层"):
            return False
        if not self._wait_popup_gone():
            self.wait_stable(quiet=True)
        return True

    def _wait_popup_gone(self, timeout_s=POPUP_GONE_S,
                         interval_s=POPUP_GONE_INTERVAL_S):
        """等遮罩**真的退掉**，而不是“画面不动了”。

        海报关掉时有淡出动画：布局没变，dHash 距离就是 0，`wait_stable` 立刻
        判“稳定”，下一轮又把这层半透明的遮罩认成浮层、在同一个坐标再点一次——
        那时按钮已经没了，点击落到首页卡片上（K80 真机 2026-12-10 就这么点到了
        “实时动账”那一栏）。所以点完要盯着它消失。
        """
        deadline = self._clock() + timeout_s
        while True:
            frame = self.device.screencap()
            if frame is not None and popup.find_close_button(frame) is None:
                return True
            if self._clock() >= deadline:
                return False
            self._sleep(interval_s)

    # ------------------------------------------------------------------
    # 看屏
    # ------------------------------------------------------------------
    def look(self):
        """截一帧并识别，返回 `(frame, lines)`；截图失败返回 `(None, [])`。"""
        frame = self.device.screencap()
        if frame is None:
            return None, []
        return frame, (self.ocr(frame) or [])

    def wait_stable(self, timeout_s=STABLE_TIMEOUT_S,
                    interval_s=STABLE_INTERVAL_S, quiet=False):
        """等画面不再变；稳定返回 True，超时返回 False。

        `quiet` 用于 `wait_page` 那种“要连等好几轮”的场合：每轮都打一行
        “页面已稳定”会把日志刷满，真正有用的“还在加载中”反而被埋掉。
        """
        deadline = self._clock() + timeout_s
        previous = None
        shots = 0
        while True:
            frame = self.device.screencap()
            if frame is None:
                self._log("等页面稳定时截图失败。")
                return False
            current = sm.dhash(frame)
            shots += 1
            if previous is not None and sm.is_stable(previous, current):
                if not quiet:
                    self._log("页面已稳定（%d 帧，距离 %d）"
                              % (shots, sm.distance(previous, current)))
                return True
            previous = current
            if self._clock() >= deadline:
                self._log("等页面稳定超时（%.0fs），继续按当前画面处理。" % timeout_s)
                return False
            self._sleep(interval_s)

    def wait_page(self, timeout_s=PAGE_TIMEOUT_S):
        """等页面**既稳定、又不在加载中**，返回最后一屏的 `(frame, lines)`。

        `wait_stable` 只看画面动没动，而“加载中...”是静止的：实机上点进
        「学习强行」后三帧 dHash 距离全 0，整屏却只有 5 行、正中写着加载中。
        所以稳定之后还要问一句 `looks_loading`；还在加载就再等一轮，直到超时。

        顺手看一眼**插屏浮层**（S22.1）：这里本来就要截图，判据又便宜
        （`core.popup` 只算屏幕中间靠下那一块），所以每等到一屏都探一次。
        广告会在启动后十几秒的任何时刻盖上来，只在启动那一刻探一次必然会漏。
        """
        deadline = self._clock() + timeout_s
        rounds = 0
        dismissed = 0
        while True:
            rounds += 1
            self.wait_stable(quiet=True)
            frame, lines = self.look()
            if frame is None:
                self._log("等页面就绪时截图失败。")
                return None, []
            if dismissed < POPUP_TRIES and self._dismiss_on(frame):
                dismissed += 1
                continue          # 遮罩没了才谈得上“这一屏是什么”
            if not sm.looks_loading(lines):
                if rounds > 1:
                    self._log("页面已就绪（等了 %d 轮）。" % rounds)
                return frame, lines
            if self._clock() >= deadline:
                self._log("页面一直在加载中（%.0fs），按当前画面继续。" % timeout_s)
                return frame, lines
            self._log("页面还在加载中，再等一轮。")
            self._sleep(SCROLL_SETTLE_S)

    def _scroll(self, frame, down=True):
        height, width = frame.shape[0], frame.shape[1]
        ok = self.device.scroll(width, height, reverse=not down)
        if ok:
            self._sleep(SCROLL_SETTLE_S)
        return ok

    def scroll_page(self, down=True, frame=None):
        """滚一屏并等它就绪，返回新的 `(frame, lines)`；滚动失败 `(None, [])`。

        列表页下钻要“找卡”时会用到：当前屏没有目标就往下翻一屏再认一次。
        与 `tap_text` 里的滚动同源，只是把“翻完再认”这一步交给调用方。
        """
        if frame is None:
            frame, _lines = self.look()
        if frame is None:
            return None, []
        if not self._scroll(frame, down=down):
            return None, []
        return self.wait_page()

    # ------------------------------------------------------------------
    # 找词并点
    # ------------------------------------------------------------------
    def tap_text(self, want, scroll_tries=SCROLL_TRIES):
        """找 `want` 并点它的中心；找不到就下滚、再上滚回来。返回是否点到。"""
        frame, lines = self.wait_page()
        if frame is None:
            self._log("找「%s」时截图失败。" % want)
            return False
        hit = sm.find_text(lines, want)
        if hit is not None:
            return self._tap_hit(want, hit)

        for step in range(scroll_tries):
            if not self._scroll(frame, down=True):
                break
            _frame, lines = self.wait_page()
            frame = _frame
            if frame is None:
                return False
            hit = sm.find_text(lines, want)
            if hit is not None:
                self._log("「%s」在下滚 %d 屏后找到。" % (want, step + 1))
                return self._tap_hit(want, hit)

        # 滚回原处：页面停在半截会让下一步的“取最上命中”越跑越偏
        for _ in range(scroll_tries + 1):
            if not self._scroll(frame, down=False):
                break
            _frame, lines = self.wait_page()
            frame = _frame
            if frame is None:
                return False
            hit = sm.find_text(lines, want)
            if hit is not None:
                self._log("「%s」在上滚回位后找到。" % want)
                return self._tap_hit(want, hit)

        self._log("当前页面找不到「%s」（已上/下各滚 %d 屏）。" % (want, scroll_tries))
        return False

    def _tap_hit(self, want, hit):
        pos, text = hit
        self._log("点击「%s」：(%.0f, %.0f)" % (want, pos[0], pos[1]))
        if not self.device.tap(pos, want):
            return False
        self.wait_stable()
        return True

    # ------------------------------------------------------------------
    def walk(self, steps):
        """按顺序点完 `steps`；返回 `(ok, 失败的词或 None)`。"""
        total = len(steps)
        for index, word in enumerate(steps, start=1):
            self._log("第 %d/%d 步：%s" % (index, total, word))
            if not self.tap_text(word):
                self._log("第 %d 步未找到「%s」，中止。" % (index, word))
                return False, word
        return True, None

    # ------------------------------------------------------------------
    # 回首页
    # ------------------------------------------------------------------
    def go_home(self, home_words=HOME_WORDS, package=None, max_back=BACK_MAX):
        """按返回键直到看见 `home_words`；回到首页返回 True。

        为什么不能“固定按 N 次”：实机上从部门页连按三次返回就**直接退到桌面**
        了（前台变成 `com.huawei.android.launcher`）。所以每按一次都要
        重新判断——已经看见首页特征词就停；前台包名换掉（退出了 App）
        也立刻停，不要继续按。

        看见插屏浮层就**点它的关闭键，而不是按返回**（S22.1）：插屏不响应返回
        键，白按六次只会退出 App。点掉之后返回键一次都不用花。
        """
        presses = 0
        taps = 0
        while True:
            frame, lines = self.look()
            if frame is None:
                return False
            if any(sm.find_text(lines, word) for word in home_words):
                if presses:
                    self._log("已回到 App 首页（按了 %d 次返回）。" % presses)
                return True
            if taps < POPUP_TRIES and self._dismiss_on(frame):
                taps += 1
                continue
            if presses and package:
                current = self.current_package()
                if current and current != package:
                    self._log("前台已变成 %s，说明退出了 App，停止按返回。" % current)
                    return False
            if presses >= max_back:
                break
            self._log("不在首页，按一次返回。")
            self.shell(["shell", "input", "keyevent", "4"])
            self.wait_stable(quiet=True)
            presses += 1
        self._log("按了 %d 次返回仍未看到首页特征词。" % max_back)
        return False
