# -*- coding: utf-8 -*-
"""网页侧 JS 片段（V4 S6b）：`core/answer/pagejs.py` 的离线回归。

这一层是纯字符串拼装 + 纯解析，不 import Qt：`probe_js` 拼出来的脚本
在没有浏览器的机器上也能对着文本断言，`parse_probe` / `clean_reply`
直接喂假值。真正的执行验证在 `tests/browser_page_child.py` 里跑
（独立进程 + 真的 WebEngine）。
"""

import json
import unittest

from core.answer import pagejs
from core.answer.sites import DEFAULT_SITES, normalize_sites

SITE = {
    "id": "demo", "name": "自检", "url": "https://example.com/",
    "input": ["div[contenteditable='true']", "textarea"],
    "send": ["button[type='submit']"],
    "assistant": ".markdown-container",
    "stop": ["button[aria-label*='停止']"],
}


class SelectorTest(unittest.TestCase):
    def test_string_and_list_both_accepted(self):
        self.assertEqual(json.loads(pagejs._selectors({"input": "textarea"}, "input")),
                         ["textarea"])
        self.assertEqual(json.loads(pagejs._selectors(
            {"input": ["a", "b"]}, "input")), ["a", "b"])

    def test_missing_or_bad_is_empty_list(self):
        for site in ({}, None, {"input": None}, {"input": 42}, {"input": [None, 7]}):
            self.assertEqual(json.loads(pagejs._selectors(site, "input")), [])

    def test_chinese_selectors_kept_readable(self):
        """选择器里的中文不转成 \\uXXXX：真机排错时要能对着日志读。"""
        raw = pagejs._selectors(SITE, "stop")
        self.assertIn("停止", raw)
        self.assertNotIn("\\u", raw)


class ProbeJsTest(unittest.TestCase):
    def test_is_an_expression_returning_json(self):
        script = pagejs.probe_js(SITE)
        self.assertTrue(script.startswith("(function(){"))
        self.assertTrue(script.endswith("()"))
        self.assertIn("JSON.stringify", script)
        for key in ("stop", "send", "text", "count", "id"):
            self.assertIn(key, script)

    def test_carries_all_three_selector_groups(self):
        script = pagejs.probe_js(SITE)
        self.assertIn("button[aria-label*='停止']", script)
        self.assertIn("button[type='submit']", script)
        self.assertIn(".markdown-container", script)

    def test_assistant_reads_last_node(self):
        script = pagejs.probe_js(SITE)
        self.assertIn("nodes[nodes.length-1]", script)
        self.assertIn("innerText", script)

    def test_id_walks_up_for_virtual_list_key(self):
        """DeepSeek 是虚拟列表：编号挂在祖先上，不在助手节点自身（2026-12-03）。"""
        script = pagejs.probe_js(SITE)
        self.assertIn("data-message-id", script)
        self.assertIn("data-virtual-list-item-key", script)
        self.assertIn("parentElement", script)

    def test_empty_site_still_produces_valid_script(self):
        script = pagejs.probe_js({})
        self.assertIn("querySelectorAll('')", script)
        self.assertTrue(script.endswith("()"))


class ReadJsTest(unittest.TestCase):
    def test_only_returns_text(self):
        script = pagejs.read_js(SITE)
        self.assertIn(".markdown-container", script)
        self.assertIn("innerText", script)
        self.assertNotIn("JSON.stringify", script)


class SendJsTest(unittest.TestCase):
    def setUp(self):
        self.script = pagejs.send_js(SITE, "答案：B")

    def test_native_setter_for_inputs(self):
        """React 只认原型链上的原生 setter，直接 el.value= 它不认。"""
        self.assertIn("getOwnPropertyDescriptor(proto,'value')", self.script)
        self.assertIn("dispatchEvent(new Event('input'", self.script)

    def test_contenteditable_uses_insert_text(self):
        self.assertIn("execCommand('insertText'", self.script)
        self.assertIn("isContentEditable", self.script)

    def test_clicks_send_then_falls_back_to_enter(self):
        self.assertIn("t.click()", self.script)
        for event in ("keydown", "keypress", "keyup"):
            self.assertIn(event, self.script)
        self.assertIn(pagejs.SENT_CLICK, self.script)
        self.assertIn(pagejs.SENT_ENTER, self.script)
        self.assertIn(pagejs.NO_INPUT, self.script)
        self.assertIn(pagejs.UNSUPPORTED_INPUT, self.script)

    def test_prefers_native_click_on_inner_button(self):
        """真机公平对比（`_build/send_probe4`）：合成的 pointerdown→click 五连
        对豆包没用（输入框里的 17 个字纹丝不动），只有原生 `click()` 才真能把
        题发出去。所以 `.click` 是主路，`__fire` 只是 `.click` 不存在时的兜底。
        """
        self.assertIn("var t=__inner(btn)", self.script)
        self.assertIn("typeof t.click==='function'", self.script)
        self.assertIn("t.click();", self.script)
        self.assertIn("else{__fire(t);}", self.script)

    def test_finds_inner_button_before_clicking(self):
        """豆包真机：选择器命中外层包装 div，真正的 <button> 在它内部。

        在外层上 click 只会向上冒泡，内部按钮永远收不到，表现是“点了没反应”。
        所以必须先往内部找 button（找不到再往上 closest），再派整套指针事件。
        """
        self.assertIn("function __inner(b)", self.script)
        self.assertIn("querySelector('button')||b.closest('button')", self.script)
        self.assertIn("[role=button]", self.script)

    def test_dispatches_full_pointer_sequence(self):
        """不少站点把提交挂在 pointerdown 上，只发 click 不够。"""
        self.assertIn("function __fire(t)", self.script)
        for event in ("pointerdown", "mousedown", "pointerup", "mouseup",
                      "click"):
            self.assertIn("'%s'" % event, self.script)
        self.assertIn("window.PointerEvent", self.script)
        self.assertIn("getBoundingClientRect", self.script)

    def test_send_no_longer_clicks_the_wrapper_directly(self):
        self.assertNotIn("{btn.click();", self.script)

    def test_text_is_json_encoded(self):
        """文本里有引号/换行也不能把脚本拼坏。"""
        tricky = '他说："选 B"\n第二行'
        script = pagejs.send_js(SITE, tricky)
        encoded = json.dumps(tricky, ensure_ascii=False)
        self.assertIn(encoded, script)
        self.assertEqual(json.loads(encoded), tricky)


class InputTextJsTest(unittest.TestCase):
    """发送后回看输入框：只读、不写、不触发事件。"""

    def setUp(self):
        self.script = pagejs.input_text_js(SITE)

    def test_reads_value_or_editable_text(self):
        self.assertIn("el.value", self.script)
        self.assertIn("isContentEditable", self.script)
        self.assertIn("innerText", self.script)

    def test_missing_input_returns_null_not_empty(self):
        """“找不到输入框”与“输入框已清空”必须能分开——校验方靠这个区分。"""
        self.assertIn("if(!el)return null;", self.script)
        self.assertIn("return null;}", self.script)

    def test_is_read_only(self):
        for marker in ("execCommand", "dispatchEvent", ".click()",
                       ".value=", "textContent="):
            self.assertNotIn(marker, self.script)

    def test_carries_input_selector(self):
        self.assertIn("div[contenteditable='true']", self.script)


class ParseProbeTest(unittest.TestCase):
    def test_normal_payload(self):
        raw = json.dumps({"stop": True, "send": False, "text": "最终答案：B"},
                         ensure_ascii=False)
        self.assertEqual(pagejs.parse_probe(raw),
                         {"stop": True, "send": False, "text": "最终答案：B",
                          "count": 0, "id": ""})

    def test_non_string_values(self):
        raw = json.dumps({"stop": 1, "send": 0, "text": 42})
        self.assertEqual(pagejs.parse_probe(raw),
                         {"stop": True, "send": False, "text": "",
                          "count": 0, "id": ""})

    def test_count_of_assistant_messages(self):
        """条数是“有没有新回复”的唯一可靠凭据（相邻两题答案一样时文本不变）。"""
        raw = json.dumps({"stop": False, "send": True, "text": "答案：A",
                          "count": 4})
        self.assertEqual(pagejs.parse_probe(raw)["count"], 4)

    def test_missing_or_bad_count_is_zero(self):
        for extra in ({}, {"count": None}, {"count": "x"}, {"count": -2}):
            raw = json.dumps(dict({"text": "答案：A"}, **extra))
            self.assertEqual(pagejs.parse_probe(raw)["count"], 0, repr(extra))

    def test_message_id_of_last_reply(self):
        """豆包每条回复带 data-message-id：条数不涨时靠它认出新回复。"""
        raw = json.dumps({"stop": False, "send": True, "text": "答案：B",
                          "count": 4, "id": "63541103829660418"})
        self.assertEqual(pagejs.parse_probe(raw)["id"], "63541103829660418")

    def test_missing_or_bad_message_id_is_empty(self):
        for extra in ({}, {"id": None}, {"id": 12}, {"id": False}):
            raw = json.dumps(dict({"text": "答案：A"}, **extra))
            self.assertEqual(pagejs.parse_probe(raw)["id"], "", repr(extra))

    def test_bad_values_are_none(self):
        """导航中/被拦截时 runJavaScript 可能回 None 或半截串，一律当读不到。"""
        for raw in (None, "", "   ", "not json", "[1,2]", "null", 42, b"{}"):
            self.assertIsNone(pagejs.parse_probe(raw), repr(raw))


class CleanReplyTest(unittest.TestCase):
    def test_strips_toolbar_lines(self):
        text = "最终答案：B\n复制\n点赞\n重新生成"
        self.assertEqual(pagejs.clean_reply(text), "最终答案：B")

    def test_keeps_body_that_mentions_toolbar_words(self):
        """正文里的"复制"是内容，不能整段删。"""
        text = "浅复制与深复制的区别如下：\n复制是值拷贝。"
        self.assertEqual(pagejs.clean_reply(text), text)

    def test_keeps_long_line_with_word(self):
        """长行里带按钮词不算工具栏（工具栏按钮文字都很短）。"""
        line = "这段解释里提到了 copy 这个词但没有关系"
        self.assertEqual(pagejs.clean_reply(line), line)

    def test_handles_newlines_and_blank_lines(self):
        text = "第一行\r\n\r\n第二行\r\n"
        self.assertEqual(pagejs.clean_reply(text), "第一行\n\n第二行")

    def test_bad_input(self):
        for value in (None, "", "   ", 42):
            self.assertEqual(pagejs.clean_reply(value), "")


class SendOkTest(unittest.TestCase):
    def test_only_click_and_enter_count(self):
        self.assertTrue(pagejs.send_ok(pagejs.SENT_CLICK))
        self.assertTrue(pagejs.send_ok(pagejs.SENT_ENTER))
        for value in (pagejs.NO_INPUT, pagejs.NO_SEND,
                      pagejs.UNSUPPORTED_INPUT, "", None, 42):
            self.assertFalse(pagejs.send_ok(value), repr(value))


class FillPressTest(unittest.TestCase):
    """真机发题走两步：`fill_js` 灌字，`press_js` 单独点发送。

    挤在同一个脚本里时 React 还没重渲染（发送键未挂载 / onClick 闭包读旧文本），
    点了等于没点——豆包真机 2026-11-27（`_build/send_probe5`）。
    """

    def setUp(self):
        self.fill = pagejs.fill_js(SITE, "答案：B")
        self.press = pagejs.press_js(SITE)

    def test_fill_returns_filled_and_does_not_click(self):
        self.assertTrue(self.fill.startswith("(function(){"))
        self.assertTrue(self.fill.endswith("()"))
        self.assertIn("return '%s';" % pagejs.FILLED, self.fill)
        self.assertNotIn(".click()", self.fill)
        self.assertNotIn("__fire", self.fill)

    def test_fill_carries_text_and_input_selector(self):
        self.assertIn("div[contenteditable='true']", self.fill)
        self.assertIn(pagejs.NO_INPUT, self.fill)
        self.assertIn(pagejs.UNSUPPORTED_INPUT, self.fill)
        self.assertIn(json.dumps("答案：B", ensure_ascii=False), self.fill)

    def test_press_only_presses(self):
        self.assertTrue(self.press.startswith("(function(){"))
        self.assertTrue(self.press.endswith("()"))
        self.assertIn(pagejs.NO_SEND, self.press)
        self.assertIn(pagejs.SENT_CLICK, self.press)
        # 只管点发送：不灌字、不回 Enter
        for marker in ("execCommand", "keydown", "KeyboardEvent"):
            self.assertNotIn(marker, self.press)

    def test_press_uses_inner_button_and_native_click(self):
        self.assertIn("__inner(btn)", self.press)
        self.assertIn("t.click()", self.press)
        self.assertIn("button[type='submit']", self.press)


class DescribeTest(unittest.TestCase):
    def test_every_result_has_chinese_name(self):
        for value in (pagejs.SENT_CLICK, pagejs.SENT_ENTER, pagejs.NO_INPUT,
                      pagejs.NO_SEND, pagejs.UNSUPPORTED_INPUT):
            text = pagejs.describe(value)
            self.assertTrue(text and text != value, repr(value))

    def test_unknown_value_is_explained(self):
        self.assertIn("无回值", pagejs.describe(""))
        self.assertIn("无回值", pagejs.describe(None))
        self.assertIn("something-else", pagejs.describe("something-else"))


class WithDefaultSitesTest(unittest.TestCase):
    def test_every_default_site_builds_all_scripts(self):
        """8 个默认站点逐个拼一遍：选择器表与 JS 模板始终能对上。"""
        sites, errors = normalize_sites(None)
        self.assertEqual(errors, [])
        self.assertEqual(len(sites), len(DEFAULT_SITES))
        for site in sites:
            for script in (pagejs.probe_js(site), pagejs.read_js(site),
                           pagejs.input_text_js(site),
                           pagejs.send_js(site, "B"),
                           pagejs.fill_js(site, "B"),
                           pagejs.press_js(site)):
                self.assertIsInstance(script, str)
                self.assertTrue(script.startswith("(function(){"))
                self.assertTrue(script.endswith("()"))


if __name__ == "__main__":
    unittest.main()
