# -*- coding: utf-8 -*-
"""外部 AI 窗口交互（PC 侧）：发题、滚动到页末、提纯答案。

V4 S4.3 起真正的逻辑在 `core.aibridge.AiBridge`，S4.4 起“一题问一次 AI”
的编排在 `core.aibridge.AiAnswerSource`。这里只剩一层壳：把外壳的标定坐标 /
日志 / 停止信号传给 core，以及失败存图这个必须知道 `stats` 的入口。
"""

from core.aibridge import AiBridge
from core.hooks import LogHooks


class AiBridgeMixin:
    """通过屏幕坐标操作外部 AI 网页：发题、滚动、读答案。"""

    def _ai_bridge(self):
        core = getattr(self, "_ai", None)
        # 每次启动都换一份参数快照（RunConfig）：cfg 变了就重建 bridge，
        # 别让上一轮的 ai_wait_ms / auto_scroll 混进本轮
        if core is None or getattr(core, "cfg", None) is not self.cfg:
            core = self._ai = AiBridge(
                self.cfg,
                hooks=LogHooks(self.log),
                driver=getattr(self, "_desktop", None),
                waiter=self._interruptible_sleep,
                should_stop=self.stop_event.is_set,
                shot_saver=self._save_ai_page_shot)
        return core

    def _send_question_to_ai(self, question_text, tip=None):
        """把 Prompt + 题干贴进外部 AI 的输入框并发送。"""
        self._ai_bridge().send_question(question_text, self.ai_input_pos,
                                        self.ai_send_pos, tip)

    def _scroll_ai_to_bottom(self):
        """滚轮到对话区页末；返回 True 表示期间被要求停止。"""
        return self._ai_bridge().scroll_to_bottom(self.scroll_pos)

    def _grab_ai_page(self):
        """截 AI 页面 ROI，返回 BGR 帧；未标定页面区域时返回 None。"""
        return self._ai_bridge().grab_page(self.ai_page_roi)

    def _read_ai_answer(self, valid_letters=None, dump=False):
        """整页 OCR 后提纯答案字母；读不到返回 None。"""
        return self._ai_bridge().read_answer(valid_letters,
                                            self.ai_page_roi, dump)

    def _wait_ai_answer(self, valid_letters):
        """轮询读取 AI 答案（重试间隔、超时与滚动细节见 core.aibridge）。"""
        return self._ai_bridge().wait_answer(valid_letters, self.ai_page_roi,
                                             self.scroll_pos)

    def _save_ai_page_shot(self, frame):
        """读不到答案时把 AI 页面存下来（排错用，只在失败时写一张）。

        真机 11-25 那道题只能靠用户手动截图才看清页面结构，而 AI 页面不在
        手机截图里；这里复用“保存每题题目截图”那个开关与目录。命名与落盘
        与题图同一口径（ai 前缀 + answered+1），实现在 `_save_shot`。
        """
        self._save_shot("ai", frame, self.stats["answered"] + 1)
