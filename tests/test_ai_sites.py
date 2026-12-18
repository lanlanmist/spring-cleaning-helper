# -*- coding: utf-8 -*-
"""S6a：`core.answer.sites` —— 站点适配器表的校验。

这张表的两个来源都要能跑：内置默认表（首版候选选择器）与 `params.json`
的 `ai_sites`（用户手改）。手改最容易出的事是少个逗号、url 写错、
把数组写成对象，所以校验的原则是**坏一条丢一条**，但一条都不剩时
必须退回默认表——空表等于功能消失，比用错的站更糟。
"""

import unittest

from core.answer import DEFAULT_SITES
from core.answer.sites import normalize_sites, pick_site, site_ids


def site(site_id="kimi", **over):
    data = {"id": site_id, "name": "Kimi", "url": "https://kimi.moonshot.cn/",
            "input": ["div"], "send": ["button"], "assistant": ".md",
            "stop": ["div.stop"]}
    data.update(over)
    return data


class DefaultTableTest(unittest.TestCase):

    def test_eight_sites_in_order(self):
        self.assertEqual(
            ["kimi", "deepseek", "doubao", "qwen", "zhipu", "yuanbao",
             "yiyan", "chatgpt"],
            site_ids(DEFAULT_SITES))

    def test_every_site_has_what_the_page_needs(self):
        for item in DEFAULT_SITES:
            self.assertTrue(item["url"].startswith("https://"), item["id"])
            self.assertTrue(item["input"], "%s 缺输入框选择器" % item["id"])
            self.assertTrue(item["send"], "%s 缺发送键选择器" % item["id"])
            self.assertTrue(item["assistant"], "%s 缺助手消息选择器" % item["id"])
            # stop 允许为空：站点没有能稳定识别的停止键时，留空比写一个
            # 会误命中的选择器更安全（DeepSeek 就是这样，见下面那条）。
            self.assertIsInstance(item["stop"], (list, tuple), item["id"])

    def test_ids_are_unique(self):
        ids = site_ids(DEFAULT_SITES)
        self.assertEqual(len(ids), len(set(ids)))


class AdaptedTest(unittest.TestCase):
    """「已适配 / 未适配」两行按钮：标记来自 `ADAPTED_IDS`，params 可覆盖。"""

    def test_only_deepseek_and_doubao_are_adapted(self):
        sites, _errors = normalize_sites(None)
        self.assertEqual(["deepseek", "doubao"],
                         [s["id"] for s in sites if s["adapted"]])

    def test_every_site_carries_the_flag(self):
        sites, _errors = normalize_sites(None)
        for item in sites:
            self.assertIsInstance(item["adapted"], bool, item["id"])

    def test_user_table_infers_flag_from_id(self):
        raw = [site("deepseek"), site("mine")]
        sites, _errors = normalize_sites(raw)
        self.assertEqual([True, False], [s["adapted"] for s in sites])

    def test_user_can_override_the_flag(self):
        raw = [site("deepseek", adapted=False), site("mine", adapted=True)]
        sites, _errors = normalize_sites(raw)
        self.assertEqual([False, True], [s["adapted"] for s in sites])

    def test_fallback_table_also_has_the_flag(self):
        sites, _errors = normalize_sites([{"id": "bad"}])   # 全部不合法 → 退回默认
        self.assertEqual(["deepseek", "doubao"],
                         [s["id"] for s in sites if s["adapted"]])


class DeepSeekSelectorTest(unittest.TestCase):
    """DeepSeek 的选择器锁在真机证据上（2026-12-03 校准）。

    旧写法 `textarea#chat-input` 在真机页面上必然落空——真实输入框是没有
    id 的 `<TEXTAREA placeholder="给 DeepSeek 发送消息 ">`，日志里的
    “页面上找不到输入框”就是它。发送键是 `div[role=button]` +
    `ds-button--primary`，点完 URL 会跳到 `/a/chat/s/<id>`。
    """

    def setUp(self):
        sites, _errors = normalize_sites(None)
        self.site = pick_site(sites, "deepseek")

    def test_input_matches_the_real_textarea(self):
        first = self.site["input"][0]
        self.assertIn("textarea", first)
        self.assertIn("placeholder", first)
        self.assertNotIn("#chat-input", " ".join(self.site["input"]))

    def test_send_matches_the_primary_button(self):
        self.assertIn("ds-button--primary", self.site["send"][0])

    def test_assistant_is_ds_markdown(self):
        self.assertEqual(".ds-markdown", self.site["assistant"])

    def test_stop_is_empty_on_purpose(self):
        # 生成中与空输入框时发送键同为 disabled 态，分不出“还在生成”
        self.assertEqual([], self.site["stop"])

    def test_both_picker_scripts_compile_against_it(self):
        from core.answer import pagejs
        fill = pagejs.fill_js(self.site, "题")
        press = pagejs.press_js(self.site)
        probe = pagejs.probe_js(self.site)
        # 灌字/读输入框走 textarea，点发送走 ds-button--primary
        self.assertIn("textarea", fill)
        self.assertIn("ds-button--primary", press)
        # probe 同时带回复容器与发送键（`stop` 为空时不该留下半截选择器）
        self.assertIn(".ds-markdown", probe)
        self.assertIn("ds-button--primary", probe)
        for script in (fill, press, probe, pagejs.input_text_js(self.site)):
            self.assertTrue(script.endswith(")()"))


class NormalizeTest(unittest.TestCase):

    def test_missing_means_default(self):
        sites, errors = normalize_sites(None)
        self.assertEqual(len(DEFAULT_SITES), len(sites))
        self.assertEqual([], errors)

    def test_user_table_replaces_default(self):
        sites, errors = normalize_sites([site("mine", name="我的")])
        self.assertEqual(1, len(sites))
        self.assertEqual("mine", sites[0]["id"])
        self.assertEqual([], errors)

    def test_bad_item_is_skipped_not_fatal(self):
        raw = [site("a"), {"id": "b", "url": "ftp://x"}, site("c")]
        sites, errors = normalize_sites(raw)
        self.assertEqual(["a", "c"], site_ids(sites))
        self.assertEqual(1, len(errors))
        self.assertIn("url", errors[0])

    def test_duplicate_id_keeps_first(self):
        raw = [site("a", name="第一个"), site("a", name="第二个")]
        sites, errors = normalize_sites(raw)
        self.assertEqual(1, len(sites))
        self.assertEqual("第一个", sites[0]["name"])
        self.assertIn("重复", errors[0])

    def test_not_a_list_falls_back(self):
        sites, errors = normalize_sites({"id": "a"})
        self.assertEqual(len(DEFAULT_SITES), len(sites))
        self.assertIn("不是数组", errors[0])

    def test_all_bad_falls_back(self):
        sites, errors = normalize_sites([{"id": "a"}, "kimi", {}])
        self.assertEqual(len(DEFAULT_SITES), len(sites))
        self.assertTrue(any("没有可用站点" in line for line in errors))

    def test_string_selector_becomes_one_item(self):
        sites, _errors = normalize_sites([site(input="div[contenteditable]")])
        self.assertEqual(["div[contenteditable]"], sites[0]["input"])

    def test_empty_selector_list_is_kept_empty(self):
        """漏写选择器不算错误：S6b 会报"这个站没配输入框"，用户可以补。"""
        sites, errors = normalize_sites([site(stop=[])])
        self.assertEqual([], sites[0]["stop"])
        self.assertEqual([], errors)

    def test_missing_name_uses_id(self):
        raw = [site("mine")]
        del raw[0]["name"]
        sites, _errors = normalize_sites(raw)
        self.assertEqual("mine", sites[0]["name"])

    def test_empty_string_skipped_in_selector_list(self):
        sites, _errors = normalize_sites([site(input=["div", "", "  "])])
        self.assertEqual(["div"], sites[0]["input"])

    def test_default_table_is_not_mutated(self):
        sites, _errors = normalize_sites(None)
        sites[0]["name"] = "被改了"
        sites[0]["input"].append("x")
        self.assertEqual("Kimi", DEFAULT_SITES[0]["name"])
        self.assertNotIn("x", DEFAULT_SITES[0]["input"])


class PickTest(unittest.TestCase):

    def test_pick_by_id(self):
        sites, _ = normalize_sites(None)
        self.assertEqual("deepseek", pick_site(sites, "deepseek")["id"])

    def test_unknown_id_falls_back_to_first(self):
        sites, _ = normalize_sites(None)
        self.assertEqual("kimi", pick_site(sites, "nope")["id"])
        self.assertEqual("kimi", pick_site(sites, None)["id"])

    def test_empty_table(self):
        self.assertIsNone(pick_site([], "kimi"))
        self.assertIsNone(pick_site(None))


if __name__ == "__main__":
    unittest.main()
