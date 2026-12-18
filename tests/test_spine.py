# -*- coding: utf-8 -*-
"""执行链 `core/spine.py`：启动 App、找词、点击、等稳定（S7.2）。

设备桩是**按页面**模拟的，不是按帧数：`ScriptedDevice` 保存当前页号，
`screencap` 吐该页的帧，`scroll` 换页，`tap` 触发动作回调。这样
`wait_stable` 连拍几帧都不影响后续断言（同一页永远同一帧 → 距离 0 →
一次就稳定），比“按调用序号发帧”好维护。

页面帧用左半/右半亮度做成有 dHash 差异的图：两张不同页要能被
`is_stable` 判成“变了”，否则等稳定会秒过、测不出东西。
"""

import unittest

import numpy as np

from core import popup
from core import spine as spine_mod
from core import supermode as sm


def make_frame(left):
    """左半 `left`、右半 `255-left`：不同页的 dHash 距离足够大。"""
    img = np.zeros((120, 120, 3), dtype="uint8")
    img[:, :60] = left
    img[:, 60:] = 255 - left
    return img


def box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def make_mask_frame(left, ring=None):
    """480x216 的“浮层帧”：左半 `left`、右半 `255-left`（保住 dHash 差异）。

    `ring=(cx, cy)` 时按真机结构画一枚白细环 + 白 ×（暗底、环外全暗），
    好让 `core.popup` 真的认出来——这条链不该靠打桩绕过判据。
    """
    height, width = 480, 216
    img = np.zeros((height, width, 3), dtype="uint8")
    img[:, :width // 2] = left
    img[:, width // 2:] = 255 - left
    if ring is not None:
        cx, cy = ring
        radius = max(6, int(round(height * popup.RING_RATIO)))
        yy, xx = np.mgrid[0:height, 0:width]
        distance = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        img[np.abs(distance - radius) <= 1.5] = 255
        for step in range(-3, 4):
            for dx, dy in ((step, step), (step, -step)):
                img[cy + dy, cx + dx] = 255
    return img


class ScriptedDevice(object):
    """按页号吐帧的假设备；`on_tap` 可在点击后换页。"""

    def __init__(self, pages, start=0, on_tap=None, tap_ok=True):
        self.pages = pages              # [{名字: 帧}]，元素是 dict
        self.index = start
        self.on_tap = on_tap
        self.tap_ok = tap_ok
        self.taps = []
        self.scrolls = []
        self.caps = 0
        self.fail_caps = False

    @property
    def page(self):
        return self.pages[self.index]

    def screencap(self):
        self.caps += 1
        if self.fail_caps:
            return None
        return self.page["frame"]

    def tap(self, pos, name=""):
        self.taps.append((name, (pos[0], pos[1])))
        if not self.tap_ok:
            return False
        if self.on_tap is not None:
            self.on_tap(self)
        return True

    def scroll(self, w, h, reverse=False):
        self.scrolls.append("up" if reverse else "down")
        if reverse:
            self.index = max(0, self.index - 1)
        else:
            self.index = min(len(self.pages) - 1, self.index + 1)
        return True


def make_pages(specs):
    """specs: [(亮度, [(box, text), ...]), ...] → ScriptedDevice 用的页列表。"""
    pages = []
    for left, lines in specs:
        pages.append({"frame": make_frame(left), "lines": lines})
    return pages


def make_ocr(pages):
    """按帧的左半亮度查表返回 OCR 行。"""
    table = {int(page["frame"][0, 0, 0]): page["lines"] for page in pages}
    return lambda frame: table.get(int(frame[0, 0, 0]), [])


class Logs(object):
    def __init__(self):
        self.lines = []

    def append(self, text):
        self.lines.append(text)

    def text(self):
        return "\n".join(self.lines)


def build(pages, start=0, on_tap=None, tap_ok=True, steps_shell=None):
    logs = Logs()
    device = ScriptedDevice(pages, start=start, on_tap=on_tap, tap_ok=tap_ok)
    shell_calls = []

    def shell(args):
        shell_calls.append(list(args))
        if steps_shell is not None:
            return steps_shell.get(" ".join(args), "")
        return ""

    spine = spine_mod.Spine(device, ocr=make_ocr(pages),
                            hooks=spine_mod.NULL_HOOKS,
                            sleep=lambda seconds: None,
                            shell=shell)
    spine.logs = logs
    spine.shell_calls = shell_calls
    # NullHooks 不打日志；测试要断言日志文本时换成记录器
    spine.hooks = type("H", (), {"on_log": lambda _self, m: logs.append(m)})()
    return spine, device


class ParseWindowTest(unittest.TestCase):
    FOCUS = ("  mCurrentFocus=Window{baad959 u0 com.jnbank.jnsg/"
             "com.jnbank.jnsg.activity.page.LoadZipActivity}")

    def test_package_and_activity(self):
        self.assertEqual(spine_mod.parse_package(self.FOCUS), "com.jnbank.jnsg")
        self.assertEqual(spine_mod.parse_activity(self.FOCUS),
                         "com.jnbank.jnsg/com.jnbank.jnsg.activity.page.LoadZipActivity")

    def test_missing_focus_line(self):
        self.assertIsNone(spine_mod.parse_package("no focus here"))
        self.assertIsNone(spine_mod.parse_package(None))


class LaunchTest(unittest.TestCase):
    def test_monkey_when_only_package(self):
        spine, _device = build(make_pages([(10, [])]))
        self.assertTrue(spine.launch_app(package="com.jnbank.jnsg"))
        self.assertEqual(spine.shell_calls[-1],
                         ["shell", "monkey", "-p", "com.jnbank.jnsg",
                          "-c", "android.intent.category.LAUNCHER", "1"])

    def test_am_start_when_activity_known(self):
        spine, _device = build(make_pages([(10, [])]))
        self.assertTrue(spine.launch_app(package="com.jnbank.jnsg",
                                        activity=".activity.page.LoadZipActivity"))
        self.assertEqual(spine.shell_calls[-1],
                         ["shell", "am", "start", "-n",
                          "com.jnbank.jnsg/.activity.page.LoadZipActivity"])

    def test_activity_already_qualified(self):
        spine, _device = build(make_pages([(10, [])]))
        spine.launch_app(package="com.jnbank.jnsg",
                         activity="com.jnbank.jnsg/.Main")
        self.assertEqual(spine.shell_calls[-1][-1], "com.jnbank.jnsg/.Main")

    def test_no_package_no_focus(self):
        spine, _device = build(make_pages([(10, [])]))
        self.assertFalse(spine.launch_app())
        self.assertIn("无法启动 App", spine.logs.text())


class PopupTest(unittest.TestCase):
    """启动后的插屏浮层（S22.1）：认出来就点掉，认不出来什么都不点。"""

    HOME = "存贷款实况"

    def home_page(self):
        return {"frame": make_mask_frame(60),
                "lines": [(box(20, 20, 200, 60), self.HOME)]}

    def test_popup_is_tapped_before_looking_for_home(self):
        """浮层盖住首页时，先点它的关闭键——按返回是关不掉插屏的。"""
        popup_page = {"frame": make_mask_frame(10, ring=(60, 389)),
                      "lines": []}
        pages = [popup_page, self.home_page()]
        spine, device = build(pages, start=0,
                              on_tap=lambda d: setattr(d, "index", 1))
        self.assertTrue(spine.open_app(package="com.jnbank.jnsg"))
        self.assertEqual(len(device.taps), 1, "只点一下关闭键")
        name, pos = device.taps[0]
        self.assertEqual(name, "关闭浮层")
        self.assertLessEqual(abs(pos[0] - 60), 8)
        self.assertLessEqual(abs(pos[1] - 389), 8)
        self.assertIn("认出一层盖住首页的浮层", spine.logs.text())
        self.assertNotIn("keyevent", " ".join(" ".join(call)
                                              for call in spine.shell_calls))

    def test_no_popup_means_no_tap(self):
        spine, device = build([self.home_page()])
        self.assertTrue(spine.open_app(package="com.jnbank.jnsg"))
        self.assertEqual(device.taps, [], "首页不该被误当成浮层")

    def test_popup_appearing_later_is_tapped_while_waiting(self):
        """广告不保证在启动那一刻出现：导航中途盖上来也要点掉。

        真机 2026-12-10（`logs/run_20261210_093252.log`）就是这样丢的：
        启动后第 6 秒还没广告，回首页之后才盖上来，第一步「学习强行」直接
        找不着——`wait_page` 每等到一屏顺手看一眼才兜得住。
        """
        popup_page = {"frame": make_mask_frame(10, ring=(60, 389)),
                      "lines": []}
        later = {"frame": make_mask_frame(120),
                 "lines": [(box(20, 20, 200, 60), self.HOME),
                           (box(20, 120, 200, 170), "学习强行")]}
        spine, device = build([self.home_page(), popup_page, later], start=0,
                              on_tap=lambda d: setattr(d, "index", 2))
        self.assertTrue(spine.open_app(package="com.jnbank.jnsg"))
        self.assertEqual(device.taps, [], "这之前还没有浮层")

        self.assertTrue(spine.tap_text("学习强行"))
        self.assertEqual([name for name, _pos in device.taps],
                         ["关闭浮层", "学习强行"])

    def test_go_home_dismisses_popup_instead_of_pressing_back(self):
        """插屏不响应返回键：看见它就点 ×，别把 6 次返回全花在它身上。"""
        popup_page = {"frame": make_mask_frame(10, ring=(60, 389)),
                      "lines": []}
        spine, device = build([popup_page, self.home_page()], start=0,
                              on_tap=lambda d: setattr(d, "index", 1))
        self.assertTrue(spine.go_home(package="com.jnbank.jnsg"))
        self.assertEqual(len(device.taps), 1)
        self.assertEqual(device.taps[0][0], "关闭浮层")
        self.assertNotIn("keyevent", " ".join(" ".join(call)
                                              for call in spine.shell_calls))

    def test_screencap_failure_does_not_raise(self):
        spine, device = build([self.home_page()])
        device.fail_caps = True
        self.assertFalse(spine.dismiss_popup())


class WaitStableTest(unittest.TestCase):
    def test_same_page_is_stable(self):
        pages = make_pages([(10, [])])
        spine, device = build(pages)
        self.assertTrue(spine.wait_stable())
        self.assertGreaterEqual(device.caps, 2)      # 至少两帧才谈得上“没变”

    def test_moving_page_times_out(self):
        pages = make_pages([(10, []), (200, [])])
        spine, device = build(pages)
        state = {"n": 0}

        def flip_page(_self):
            state["n"] += 1
            device.index = state["n"] % 2

        device.on_tap = flip_page
        # 每帧都换页 → 永远不稳定
        original = device.screencap

        def screencap():
            device.index = 0 if device.index else 1
            return original()

        device.screencap = screencap
        self.assertFalse(spine.wait_stable(timeout_s=0.0))
        self.assertIn("超时", spine.logs.text())

    def test_capture_failure(self):
        spine, device = build(make_pages([(10, [])]))
        device.fail_caps = True
        self.assertFalse(spine.wait_stable())


class TapTextTest(unittest.TestCase):
    LEARN = (40, [(box(300, 1300, 520, 1390), "学习强行")])

    def test_hit_on_first_screen_and_no_scroll(self):
        pages = make_pages([self.LEARN])
        spine, device = build(pages)
        self.assertTrue(spine.tap_text("学习强行"))
        self.assertEqual(len(device.taps), 1)
        name, pos = device.taps[0]
        self.assertEqual(name, "学习强行")
        self.assertAlmostEqual(pos[0], 410.0)        # (300+520)/2
        self.assertAlmostEqual(pos[1], 1345.0)       # (1300+1390)/2
        self.assertEqual(device.scrolls, [])

    def test_found_after_scrolling_down(self):
        pages = make_pages([(30, []), (40, [(box(80, 900, 400, 990), "我的任务")])])
        spine, device = build(pages)
        self.assertTrue(spine.tap_text("我的任务"))
        self.assertEqual(device.scrolls, ["down"])
        self.assertEqual(len(device.taps), 1)
        self.assertIn("下滚 1 屏后找到", spine.logs.text())

    def test_not_found_after_both_directions(self):
        pages = make_pages([(30, [])])               # 一页到底，滚不动
        spine, device = build(pages)
        self.assertFalse(spine.tap_text("信息技术部"))
        self.assertEqual(device.taps, [])
        # 下滚 2 次 + 上滚回位 3 次
        self.assertEqual(device.scrolls, ["down", "down", "up", "up", "up"])
        self.assertIn("找不到「信息技术部」", spine.logs.text())

    def test_tap_failure_is_reported(self):
        pages = make_pages([self.LEARN])
        spine, device = build(pages, tap_ok=False)
        self.assertFalse(spine.tap_text("学习强行"))
        self.assertEqual(len(device.taps), 1)        # 点过，但设备说没成功

    def test_capture_failure(self):
        spine, device = build(make_pages([self.LEARN]))
        device.fail_caps = True
        self.assertFalse(spine.tap_text("学习强行"))
        self.assertIn("截图失败", spine.logs.text())


class WalkTest(unittest.TestCase):
    HOME = (40, [(box(300, 1300, 520, 1390), "学习强行")])
    STUDY = (90, [(box(80, 400, 300, 490), "信息技术部")])

    def test_two_steps_with_page_transitions(self):
        pages = make_pages([self.HOME, self.STUDY])
        spine, device = build(pages, on_tap=lambda d: setattr(d, "index", min(1, d.index + 1)))
        ok, failed = spine.walk(["学习强行", "信息技术部"])
        self.assertTrue(ok)
        self.assertIsNone(failed)
        self.assertEqual([name for name, _pos in device.taps],
                         ["学习强行", "信息技术部"])
        self.assertIn("第 2/2 步：信息技术部", spine.logs.text())

    def test_reports_the_step_that_failed(self):
        pages = make_pages([self.HOME])               # 点完还在首页，没有第二步的词
        spine, device = build(pages)
        ok, failed = spine.walk(["学习强行", "信息技术部"])
        self.assertFalse(ok)
        self.assertEqual(failed, "信息技术部")
        self.assertEqual(len(device.taps), 1)
        self.assertIn("第 2 步未找到「信息技术部」", spine.logs.text())


class WaitPageTest(unittest.TestCase):
    """稳定 ≠ 就绪：加载中的画面是静止的，要再等一轮。"""

    def _seq_device(self, pages):
        """按 screencap 顺序吐帧的桩；用尽后重复最后一帧。"""
        frames = [page["frame"] for page in pages]
        holder = {"i": 0}

        class Seq(object):
            def __init__(self):
                self.taps = []
                self.scrolls = []

            def screencap(self):
                frame = frames[min(holder["i"], len(frames) - 1)]
                holder["i"] += 1
                return frame

            def tap(self, pos, name=""):
                self.taps.append((name, tuple(pos)))
                return True

            def scroll(self, w, h, reverse=False):
                self.scrolls.append("up" if reverse else "down")
                return True

        return Seq()

    def test_waits_until_loading_text_gone(self):
        loading = {"frame": make_frame(60),
                   "lines": [(box(480, 1180, 720, 1250), "加载中...")]}
        ready = {"frame": make_frame(140),
                 "lines": [(box(80, 400, 300, 490), "信息技术部")]}
        # 加载页三帧（稳定两帧 + look 一帧），然后才是内容页
        device = self._seq_device([loading, loading, loading, ready, ready, ready])
        logs = Logs()
        spine = spine_mod.Spine(device, ocr=make_ocr([loading, ready]),
                                hooks=spine_mod.NULL_HOOKS,
                                sleep=lambda seconds: None,
                                shell=lambda args: "")
        spine.hooks = type("H", (), {"on_log": lambda _self, m: logs.append(m)})()

        frame, lines = spine.wait_page()
        self.assertIsNotNone(frame)
        self.assertEqual(sm.find_text(lines, "信息技术部")[0], (190.0, 445.0))
        self.assertIn("再等一轮", logs.text())
        self.assertIn("等了 2 轮", logs.text())

    def test_gives_up_when_loading_forever(self):
        loading = {"frame": make_frame(60),
                   "lines": [(box(480, 1180, 720, 1250), "加载中...")]}
        device = self._seq_device([loading])
        logs = Logs()
        spine = spine_mod.Spine(device, ocr=make_ocr([loading]),
                                hooks=spine_mod.NULL_HOOKS,
                                sleep=lambda seconds: None,
                                shell=lambda args: "")
        spine.hooks = type("H", (), {"on_log": lambda _self, m: logs.append(m)})()
        frame, lines = spine.wait_page(timeout_s=0.0)
        self.assertIsNotNone(frame)          # 不崩，按当前画面继续
        self.assertTrue(sm.looks_loading(lines))
        self.assertIn("一直在加载中", logs.text())


class GoHomeTest(unittest.TestCase):
    """回首页不能“固定按 N 次”：实机上三次返回就直接退到桌面了。"""

    HOME = (40, [(box(180, 340, 520, 390), "存贷款实况"),
                 (box(150, 800, 260, 850), "待办事项")])
    DEEP = (90, [(box(400, 430, 620, 480), "信息技术部(6)")])

    def test_already_home_never_presses_back(self):
        spine, _device = build(make_pages([self.HOME]))
        self.assertTrue(spine.go_home())
        self.assertEqual(spine.shell_calls, [])
        self.assertNotIn("按一次返回", spine.logs.text())

    def test_presses_back_until_home_words_show(self):
        pages = make_pages([self.DEEP, self.DEEP, self.HOME])
        spine, device = build(pages)

        # 每按一次返回就往前退一页：DEEP → DEEP → HOME
        def shell(args):
            spine.shell_calls.append(list(args))
            if args[-1] == "4":
                device.index = min(len(pages) - 1, device.index + 1)
            return ""

        spine.shell_calls = []
        spine._shell = shell
        self.assertTrue(spine.go_home())
        self.assertEqual(len(spine.shell_calls), 2)
        self.assertIn("按了 2 次返回", spine.logs.text())

    def test_stops_when_app_left_foreground(self):
        pages = make_pages([self.DEEP])
        spine, _device = build(pages)
        calls = []

        def shell(args):
            calls.append(list(args))
            if args[:3] == ["shell", "dumpsys", "window"]:
                return ("  mCurrentFocus=Window{1 u0 com.huawei.android.launcher/"
                        "com.huawei.android.launcher.unihome.UniHomeLauncher}")
            return ""

        spine._shell = shell
        self.assertFalse(spine.go_home(package="com.jnbank.jnsg"))
        self.assertIn("退出了 App", spine.logs.text())
        # 第 1 轮发现不在首页 → 按一次返回；第 2 轮发现包名变了 → 停
        self.assertEqual([c for c in calls if c[-1] == "4"], [["shell", "input",
                                                              "keyevent", "4"]])

    def test_gives_up_after_max_back(self):
        pages = make_pages([self.DEEP])
        spine, _device = build(pages)
        presses = []

        def shell(args):
            presses.append(list(args))
            return ""

        spine._shell = shell
        self.assertFalse(spine.go_home(max_back=2))
        self.assertEqual(len(presses), 2)
        self.assertIn("仍未看到首页特征词", spine.logs.text())


class ScrollPageTest(unittest.TestCase):
    """S11：`scroll_page()` 就是“滚一屏 + 等它就绪”，找卡时靠它翻列表。"""

    PAGES = [(10, [(box(0, 0, 10, 10), "第一屏")]),
             (200, [(box(0, 0, 10, 10), "第二屏")])]

    def test_scrolls_down_and_returns_the_new_screen(self):
        pages = make_pages(self.PAGES)
        spine, device = build(pages)
        frame, lines = spine.scroll_page()
        self.assertIsNotNone(frame)
        self.assertEqual(["down"], device.scrolls)
        self.assertEqual(pages[1]["lines"], lines)

    def test_scrolls_up_when_asked(self):
        pages = make_pages(self.PAGES)
        spine, device = build(pages, start=1)
        _frame, lines = spine.scroll_page(down=False)
        self.assertEqual(["up"], device.scrolls)
        self.assertEqual(pages[0]["lines"], lines)

    def test_failed_capture_returns_empty(self):
        spine, device = build(make_pages(self.PAGES))
        device.fail_caps = True
        self.assertEqual((None, []), spine.scroll_page())


class DashboardReadTest(unittest.TestCase):
    """走到仪表盘后，`look()` 的结果直接能喂给 `dashboard_rows`。"""

    def test_rows_from_spine_look(self):
        lines = [
            (box(40, 300, 400, 350), "研发陪练"),
            (box(600, 305, 760, 350), "3/10"),
            (box(800, 300, 1000, 350), "前往答题"),
        ]
        spine, _device = build(make_pages([(50, lines)]))
        frame, got = spine.look()
        self.assertIsNotNone(frame)
        rows = sm.dashboard_rows(got)
        self.assertEqual(len(rows), 1)
        self.assertEqual(sm.progress_text(rows[0]), "3/10")
        self.assertIsNotNone(sm.pick_pending(rows))


if __name__ == "__main__":
    unittest.main()
