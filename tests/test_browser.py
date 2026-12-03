# -*- coding: utf-8 -*-
"""内置浏览器模型（V4 S6b）：`ui/browser.py` 的单元测试。

不碰 WebEngine：`BrowserModel(evaluator=...)` 能替换掉"在页面上跑 JS"，
于是站点切换、参数落盘、探针解析、发送/读取的日志全都能在无浏览器
的环境里断言。真正跑 JS 的那一层在 `tests/test_browser_page.py`
（独立子进程）。
"""

import json
import os
import shutil
import tempfile
import unittest

from core.answer import pagejs
from core.answer.wait import Probe
from ui import browser as browser_module
from ui.browser import BrowserModel, BrowserUnavailable


def cleanup_dir(path):
    shutil.rmtree(path, ignore_errors=True)


def write_params(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def read_params(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class BrowserModelTestBase(unittest.TestCase):
    def make_model(self, params=None, evaluator=None, pause=None):
        """建一份临时 params 与模型；日志收进 self.messages。"""
        tmp = tempfile.mkdtemp(prefix="cleanhelper-browser-")
        self.addCleanup(cleanup_dir, tmp)
        path = os.path.join(tmp, "params.json")
        write_params(path, params if params is not None else {"ai_site": "kimi"})
        self.messages = []
        model = BrowserModel(params_path=path, log=self.messages.append,
                             evaluator=evaluator,
                             # 发送后校验前的等待在测试里不必真等
                             pause=pause or (lambda seconds: None))
        self.params_path = path
        return model

    def written(self):
        return read_params(self.params_path)


def sending_evaluator(result=pagejs.SENT_CLICK, leftover="",
                      fill=pagejs.FILLED):
    """按脚本区分 `send_text` 的三类调用：灌字 / 点发送 / 回看输入框。

    - `fill_js` 末尾回 `filled`；
    - `press_js` 里带着“找不到发送键就回 no-send”那句；
    - `input_text_js` 靠 `if(!el)return null;` 认（`fill_js` 遇同样情况回的是
      `no-input`，`probe_js` 里也没有这一句）。
    """
    def evaluator(script):
        if "if(!el)return null;" in script:
            return leftover
        if "return '%s';})()" % pagejs.FILLED in script:
            return fill
        return result
    return evaluator


class SiteTest(BrowserModelTestBase):
    def test_default_sites_and_saved_site(self):
        model = self.make_model({"ai_site": "deepseek"})
        self.assertEqual(len(model.sites), 8)
        self.assertEqual(model.siteId, "deepseek")
        self.assertEqual(model.url, "https://chat.deepseek.com/")
        self.assertEqual(model.siteName, "DeepSeek")

    def test_sites_carry_adapted_flag_for_the_two_row_layout(self):
        """QML 分两行画按钮全靠这个字段（S16）。"""
        model = self.make_model({})
        flags = {s["id"]: s["adapted"] for s in model.sites}
        self.assertTrue(flags["deepseek"])
        self.assertTrue(flags["doubao"])
        self.assertFalse(flags["kimi"])
        self.assertFalse(flags["chatgpt"])

    def test_unknown_saved_site_falls_back_to_first(self):
        model = self.make_model({"ai_site": "no-such-site"})
        self.assertEqual(model.siteId, "kimi")
        self.assertEqual(model.siteName, "Kimi")

    def test_params_override_replaces_table(self):
        """params.json 的 ai_sites 整条覆盖；坏掉一条只丢一条。"""
        model = self.make_model({"ai_sites": [
            {"id": "mine", "name": "我的站", "url": "https://example.com/",
             "input": "textarea", "send": "button", "assistant": "#a",
             "stop": "#s"},
            {"id": "bad", "url": "ftp://nope"},
        ], "ai_site": "mine"})
        self.assertEqual([s["id"] for s in model.sites], ["mine"])
        self.assertEqual(model.siteId, "mine")
        self.assertTrue(any("已跳过" in m for m in self.messages))

    def test_select_site_updates_params_and_signal(self):
        model = self.make_model({"ai_site": "kimi"})
        seen = []
        model.siteChanged.connect(lambda: seen.append(model.siteId))
        model.selectSite("qwen")
        self.assertEqual(model.siteId, "qwen")
        self.assertEqual(self.written()["ai_site"], "qwen")
        self.assertEqual(seen, ["qwen"])
        self.assertIn("已切换到 通义千问", model.status)

    def test_select_same_site_is_noop(self):
        model = self.make_model({"ai_site": "kimi"})
        model.selectSite("kimi")
        self.assertFalse(any("切到" in m for m in self.messages))


class ProbeTest(BrowserModelTestBase):
    def test_probe_parses_json_and_cleans_text(self):
        raw = json.dumps({"stop": False, "send": True,
                          "text": "最终答案：B\n复制\n点赞"}, ensure_ascii=False)
        model = self.make_model(evaluator=lambda script: raw)
        probe = model.probe()
        self.assertIsInstance(probe, Probe)
        self.assertFalse(probe.has_stop)
        self.assertTrue(probe.send_enabled)
        self.assertEqual(probe.text, "最终答案：B")

    def test_bad_payload_is_treated_as_still_generating(self):
        """JS 回值不可解析（导航中/被拦截）→ 绝不把半截当最终答案。"""
        for raw in (None, "", "半截", "[]", 42):
            model = self.make_model(evaluator=lambda script, raw=raw: raw)
            probe = model.probe()
            self.assertTrue(probe.has_stop, repr(raw))
            self.assertEqual(probe.text, "")

    def test_unavailable_browser_is_still_generating(self):
        def explode(script):
            raise BrowserUnavailable("JS 执行超时（2.0s）")

        model = self.make_model(evaluator=explode)
        probe = model.probe()
        self.assertTrue(probe.has_stop)
        self.assertFalse(probe.send_enabled)
        self.assertTrue(any("读取失败" in m for m in self.messages))

    def test_probe_uses_current_site_selectors(self):
        seen = []

        def capture(script):
            seen.append(script)
            return json.dumps({"stop": False, "send": True, "text": "B"})

        model = self.make_model(evaluator=capture, params={"ai_site": "chatgpt"})
        model.probe()
        self.assertIn("data-message-author-role=", seen[0])


class SendReadTest(BrowserModelTestBase):
    def test_send_logs_click(self):
        model = self.make_model(evaluator=sending_evaluator())
        self.assertEqual(model.send_text("B"), pagejs.SENT_CLICK)
        self.assertTrue(any("点击发送键" in m for m in self.messages))

    def test_fill_and_press_are_separate_js_calls(self):
        """灌字与点击必须分两次跑：React 要趁中间这一拍重渲染（豆包真机结论）。"""
        seen = []

        def evaluator(script):
            if "if(!el)return null;" in script:
                return ""
            if "return '%s';})()" % pagejs.FILLED in script:
                seen.append("fill")
                return pagejs.FILLED
            seen.append("press")
            return pagejs.SENT_CLICK

        model = self.make_model(evaluator=evaluator)
        self.assertEqual(model.send_text("B"), pagejs.SENT_CLICK)
        self.assertEqual(seen, ["fill", "press"])

    def test_waits_for_send_button_before_giving_up(self):
        """豆包在输入框有字之前不渲染发送键：press_js 要重试几次再放弃。"""
        state = {"press_calls": 0}

        def evaluator(script):
            if "if(!el)return null;" in script:
                return ""
            if "return '%s';})()" % pagejs.FILLED in script:
                return pagejs.FILLED
            state["press_calls"] += 1
            if state["press_calls"] < 3:
                return pagejs.NO_SEND
            return pagejs.SENT_CLICK

        model = self.make_model(evaluator=evaluator)
        self.assertEqual(model.send_text("B"), pagejs.SENT_CLICK)
        self.assertEqual(state["press_calls"], 3)
        self.assertFalse(any("没能发出题目" in m for m in self.messages))

    def test_fill_retries_until_input_appears(self):
        """页面刚载入时输入框还没渲染：fill_js 多试几次再报 no-input。"""
        state = {"fill_calls": 0}

        def evaluator(script):
            if "if(!el)return null;" in script:
                return ""
            if "return '%s';})()" % pagejs.FILLED in script:
                state["fill_calls"] += 1
                if state["fill_calls"] < 3:
                    return pagejs.NO_INPUT
                return pagejs.FILLED
            return pagejs.SENT_CLICK

        model = self.make_model(evaluator=evaluator)
        self.assertEqual(model.send_text("B"), pagejs.SENT_CLICK)
        self.assertEqual(state["fill_calls"], 3)

    def test_send_without_any_send_button_is_no_send(self):
        model = self.make_model(
            evaluator=sending_evaluator(result=pagejs.NO_SEND))
        self.assertEqual(model.send_text("B"), pagejs.NO_SEND)
        self.assertTrue(any("没能发出题目" in m for m in self.messages))

    def test_send_failure_logs_reason(self):
        model = self.make_model(
            evaluator=sending_evaluator(fill=pagejs.NO_INPUT))
        self.assertEqual(model.send_text("B"), pagejs.NO_INPUT)
        self.assertTrue(any("没能发出题目" in m for m in self.messages))

    def test_clicked_but_text_left_in_box_is_no_send(self):
        """Kimi 未登录：点到发送键了，但输入框里的字没被收走 —— 算没发出去。"""
        model = self.make_model(evaluator=sending_evaluator(leftover="答案：B"))
        self.assertEqual(model.send_text("答案：B"), pagejs.NO_SEND)
        self.assertTrue(any("登录态失效" in m for m in self.messages))
        self.assertFalse(any("题目已通过内置浏览器发送" in m
                             for m in self.messages))

    def test_empty_box_after_click_counts_as_sent(self):
        """正常站点把字收走了（回空串）：这是一次成功的发送。"""
        model = self.make_model(evaluator=sending_evaluator(leftover=""))
        self.assertEqual(model.send_text("答案：B"), pagejs.SENT_CLICK)

    def test_read_back_failure_does_not_veto_send(self):
        """回看那一步读不到（超时/页面跳转）时不能吞掉已发出的题。"""
        def evaluator(script):
            if "if(!el)return null;" in script:
                raise BrowserUnavailable("JS 执行超时（2.0s）")
            if "return '%s';})()" % pagejs.FILLED in script:
                return pagejs.FILLED
            return pagejs.SENT_CLICK

        model = self.make_model(evaluator=evaluator)
        self.assertEqual(model.send_text("答案：B"), pagejs.SENT_CLICK)
        self.assertTrue(any("按已发送处理" in m for m in self.messages))

    def test_read_reply_cleans_toolbar(self):
        model = self.make_model(
            evaluator=lambda script: "答案：A, C\n复制\n重新生成")
        self.assertEqual(model.read_reply(), "答案：A, C")

    def test_read_reply_on_bad_value(self):
        model = self.make_model(evaluator=lambda script: None)
        self.assertEqual(model.read_reply(), "")

    def test_unavailable_send_is_empty(self):
        def explode(script):
            raise BrowserUnavailable("内置浏览器尚未就绪")

        model = self.make_model(evaluator=explode)
        self.assertEqual(model.send_text("B"), "")
        self.assertTrue(any("发送失败" in m for m in self.messages))


class HiddenTest(BrowserModelTestBase):
    def test_hidden_starts_false(self):
        model = self.make_model()
        self.assertFalse(model.hidden)

    def test_set_hidden_signals_and_logs(self):
        model = self.make_model()
        seen = []
        model.hiddenChanged.connect(lambda: seen.append(model.hidden))
        model.setHidden(True)
        model.setHidden(True)                 # 同值不重复发信号
        model.setHidden(False)
        self.assertEqual(seen, [True, False])
        self.assertFalse(model.hidden)
        self.assertTrue(any("已隐藏" in m for m in self.messages))
        self.assertTrue(any("已显示" in m for m in self.messages))

    def test_hidden_during_run_reads_params(self):
        model = self.make_model({"browser_hidden_during_run": False})
        self.assertFalse(model.hidden_during_run())

    def test_hidden_during_run_defaults_true(self):
        model = self.make_model({})
        self.assertTrue(model.hidden_during_run())


class CallGuardTest(BrowserModelTestBase):
    def test_call_without_view_raises(self):
        """没起来就报错——调用方要按"读不到"处理，不能当成"页面稳定"。"""
        model = self.make_model()             # 无 evaluator、无 view
        with self.assertRaises(BrowserUnavailable):
            model.call("1+1")

    def test_status_tells_user_browser_is_not_started(self):
        model = self.make_model()
        self.assertFalse(model.ready)
        self.assertIn("尚未启动", model.status)


class ProfilePathsTest(unittest.TestCase):
    def test_profile_under_local_app_data(self):
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = os.path.join(tempfile.gettempdir(), "fake-local")
        self.addCleanup(self._restore, old)
        profile, cache = browser_module.profile_paths()
        self.assertTrue(profile.endswith(os.path.join("CleanHelper", "webprofile")))
        self.assertEqual(cache, os.path.join(profile, "cache"))
        self.assertTrue(profile.startswith("fake-local") or "fake-local" in profile)

    @staticmethod
    def _restore(old):
        if old is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = old


if __name__ == "__main__":
    unittest.main()
