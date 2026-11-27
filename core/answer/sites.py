# -*- coding: utf-8 -*-
"""站点适配器（V4 S6a）：每个 AI 网页该往哪打、从哪读。

一张表，四项选择器 + 一个地址：输入框、发送键、助手消息、停止键。S6b 的
浏览器只认这张表，不认站点名——加一个站就是加一行 JSON，不改代码。

**选择器状态**：下面这 8 条是首版候选（按各站公开 DOM 的常见形态写的），
S6b 逐站用真机校准后回填；用户也可以在 `params.json` 的 `ai_sites` 里
整条覆盖。所以这里给出的是"能跑起来的起点"，不是"已验证的定值"——
真机上某个站没命中，先改 params.json，不用等发版。

为什么不硬编码进 JS：站点改版是常态，改版时用户自己改一行 JSON 就能救，
比等一个版本快得多。
"""

import copy

# 默认站点表。顺序即 AI 页的按钮顺序
DEFAULT_SITES = (
    {
        "id": "kimi",
        "name": "Kimi",
        "url": "https://kimi.moonshot.cn/",
        "input": ["div[contenteditable='true']", "textarea"],
        "send": ["div[class*='send-button']", "button[type='submit']"],
        "assistant": ".markdown-container",
        "stop": ["div[class*='stop-generate']", "button[aria-label*='停止']"],
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "url": "https://chat.deepseek.com/",
        "input": ["textarea#chat-input", "div[contenteditable='true']"],
        "send": ["div[role='button'][aria-disabled='false']",
                 "button[type='submit']"],
        "assistant": ".ds-markdown",
        "stop": ["div[class*='stop']", "button[aria-label*='停止']"],
    },
    {
        "id": "doubao",
        "name": "豆包",
        "url": "https://www.doubao.com/chat/",
        "input": ["textarea", "div[contenteditable='true']"],
        "send": ["button[data-chat-action='send']",
                 "button[data-testid='chat_input_send_button']",
                 "button[type='submit']", "div[class*='send']"],
        "assistant": "[class*='receive'] > div > div:first-child",
        "stop": ["[class*='stop']", "button[aria-label*='停止']"],
    },
    {
        "id": "qwen",
        "name": "通义千问",
        "url": "https://tongyi.aliyun.com/qianwen/",
        "input": ["textarea", "div[contenteditable='true']"],
        "send": ["button[type='submit']", "div[class*='send']"],
        "assistant": "[class*='answer']",
        "stop": ["[class*='stop']", "button[aria-label*='停止']"],
    },
    {
        "id": "zhipu",
        "name": "智谱清言",
        "url": "https://chatglm.cn/",
        "input": ["div[contenteditable='true']", "textarea"],
        "send": ["div[class*='send']", "button[type='submit']"],
        "assistant": "[class*='markdown']",
        "stop": ["[class*='stop']", "button[aria-label*='停止']"],
    },
    {
        "id": "yuanbao",
        "name": "腾讯元宝",
        "url": "https://yuanbao.tencent.com/",
        "input": ["div[contenteditable='true']", "textarea"],
        "send": ["div[class*='send']", "button[type='submit']"],
        "assistant": "[class*='markdown']",
        "stop": ["[class*='stop']", "button[aria-label*='停止']"],
    },
    {
        "id": "yiyan",
        "name": "文心一言",
        "url": "https://yiyan.baidu.com/",
        "input": ["div[contenteditable='true']", "textarea"],
        "send": ["div[class*='send']", "button[type='submit']"],
        "assistant": "[class*='markdown']",
        "stop": ["[class*='stop']", "button[aria-label*='停止']"],
    },
    {
        "id": "chatgpt",
        "name": "ChatGPT",
        "url": "https://chatgpt.com/",
        "input": ["div[contenteditable='true']", "textarea#prompt-textarea"],
        "send": ["button[data-testid='send-button']", "button[type='submit']"],
        "assistant": "[data-message-author-role='assistant']",
        "stop": ["button[data-testid='stop-button']",
                 "button[aria-label*='Stop']"],
    },
)

# 选择器字段：统一成"字符串列表，按顺序试"
_LIST_FIELDS = ("input", "send", "stop")
# 文本字段
_TEXT_FIELDS = ("assistant",)


def _selectors(value):
    """把一个选择器字段统一成 list[str]：字符串算一项，别的非空项才收。"""
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value
                if isinstance(v, str) and v.strip()]
    return []


def _one_site(raw):
    """校验单个站点；不合法返回 (None, 原因)，合法返回 (站点, None)。"""
    if not isinstance(raw, dict):
        return None, "不是对象"
    site_id = str(raw.get("id") or "").strip()
    if not site_id:
        return None, "缺 id"
    url = str(raw.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return None, "url 不是 http(s)"
    site = {
        "id": site_id,
        "name": str(raw.get("name") or site_id).strip() or site_id,
        "url": url,
    }
    for field in _LIST_FIELDS:
        site[field] = _selectors(raw.get(field))
    for field in _TEXT_FIELDS:
        site[field] = str(raw.get(field) or "").strip()
    return site, None


def normalize_sites(raw=None, default=None):
    """`params.json` 的 `ai_sites` → `(站点表, 错误列表)`。

    坏一条只丢一条：用户手改 JSON 打错一个字符，不该让整个 AI 页打不开。
    但一条都不剩时退回默认表——空表等于功能消失，比用错的站更糟。
    """
    fallback = [copy.deepcopy(s) for s in (default or DEFAULT_SITES)]
    if raw is None:
        return fallback, []
    if not isinstance(raw, (list, tuple)):
        return fallback, ["ai_sites 不是数组，已改用内置站点表"]

    sites, errors, seen = [], [], set()
    for index, item in enumerate(raw):
        site, why = _one_site(item)
        if site is None:
            errors.append("ai_sites[%d] 已跳过：%s" % (index, why))
            continue
        if site["id"] in seen:
            errors.append("ai_sites[%d] 已跳过：id %s 重复"
                          % (index, site["id"]))
            continue
        seen.add(site["id"])
        sites.append(site)

    if not sites:
        errors.append("ai_sites 没有可用站点，已改用内置站点表")
        return fallback, errors
    return sites, errors


def site_ids(sites):
    """站点 id 列表（AI 页按这个顺序画按钮）。"""
    return [site.get("id") for site in (sites or ()) if site.get("id")]


def pick_site(sites, site_id=None):
    """按 id 取站点；找不到就取第一个。空表返回 None。"""
    sites = list(sites or ())
    if not sites:
        return None
    for site in sites:
        if site.get("id") == site_id:
            return site
    return sites[0]
