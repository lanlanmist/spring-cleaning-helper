# -*- coding: utf-8 -*-
"""S6a：内置浏览器问答链路里**不需要浏览器**的那一半。

三块，全部是纯逻辑，没有 Qt、没有网络、不碰手机：

- `extract`：把 AI 的整段回复提纯成选项字母（四层规则 + 判断题 + 多选）；
- `sites`：站点适配器（输入框 / 发送键 / 助手消息 / 停止键的选择器），
  默认表内置，params.json 可覆盖；
- `wait`：页面稳定判定（"生成中"→"稳定"），替代原来固定等 15 秒。

S6b 再接 WebEngine：本包只负责"拿到一段文本之后怎么判"与"该往哪个
选择器上打"，于是浏览器那部分出问题时，这里可以整套离线回归。
"""

from core.answer.extract import (extract_answer, is_judge, looks_multi,
                                normalize)
from core.answer.sites import (DEFAULT_SITES, normalize_sites, pick_site,
                               site_ids)
from core.answer.wait import AnswerWaiter, Probe

__all__ = [
    "AnswerWaiter",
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
