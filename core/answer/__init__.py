# -*- coding: utf-8 -*-
"""S6a：内置浏览器问答链路里**不需要浏览器**的那一半。

三块，全部是纯逻辑，没有 Qt、没有网络、不碰手机：

- `extract`：把 AI 的整段回复提纯成选项字母（四层规则 + 判断题 + 多选）；
- `sites`：站点适配器（输入框 / 发送键 / 助手消息 / 停止键的选择器），
  默认表内置，params.json 可覆盖；
- `wait`：页面稳定判定（"生成中"→"稳定"），替代原来固定等 15 秒；
- `pagejs`：选择器 → 可直接跑的 JS 片段（S6b）；
- `source`：`BrowserAnswerSource`，把上面四块拼成 `Session.answerer`（S6b）。

S6b 把 WebEngine 接上之后，本包仍不 import Qt：浏览器以鸭子类型注入，
于是这里可以整套离线回归。
"""

from core.answer.extract import (extract_answer, is_judge, looks_multi,
                                normalize)
from core.answer.sites import (ADAPTED_IDS, DEFAULT_SITES, normalize_sites,
                               pick_site, site_ids)
from core.answer.source import BrowserAnswerSource
from core.answer.wait import AnswerWaiter, Probe

__all__ = [
    "ADAPTED_IDS",
    "AnswerWaiter",
    "BrowserAnswerSource",
    "DEFAULT_SITES",
    "Probe",
    "extract_answer",
    "is_judge",
    "looks_multi",
    "normalize",
    "normalize_sites",
    "pick_site",
    "site_ids",
]
