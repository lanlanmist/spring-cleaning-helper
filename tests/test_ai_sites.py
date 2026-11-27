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
            self.assertTrue(item["stop"], "%s 缺停止键选择器" % item["id"])

    def test_ids_are_unique(self):
        ids = site_ids(DEFAULT_SITES)
        self.assertEqual(len(ids), len(set(ids)))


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
