r"""ai.py —— 本地 AI 助手（Qwen3-0.6B）的四个接口：状态 / 下载 / 解析 / 删除。

【为什么 ai-parse 不直接返回解析结果】
本地推理是几十秒级的操作，而 Qt 的 Slot 在主线程执行——如果在 handler 里同步
等待 llama-server，整个界面会冻住。所以这里只负责「把任务交给 LlmManager 的
后台线程」就返回，真正的结果由前端用 ai-status 轮询读取（线程模型见 llm.py）。
"""

from __future__ import annotations

from ..llm import get_manager
from .base import HandlerMixin
from .envelope import ok

__all__ = ["AiHandlers"]


class AiHandlers(HandlerMixin):
    """本地 AI 助手：下载模型、解析自然语言日程。"""

    def _handle_ai_status(self) -> dict:
        return ok(get_manager().status())

    def _handle_ai_download(self) -> dict:
        return ok(get_manager().start_download())

    def _handle_ai_parse(self, payload) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("解析请求格式无效")
        text = str(payload.get("text") or "").strip()
        if not text:
            raise ValueError("先写点什么再让 AI 解析")
        if len(text) > 5000:
            raise ValueError("内容太长了，AI 一次最多读 5000 字")
        task = payload.get("task")
        if not isinstance(task, dict):
            task = None
        action = str(payload.get("action") or "").strip() or None
        categories = [
            category["id"]
            for category in self.store.state.get("categories", [])
            if isinstance(category, dict) and category.get("id")
        ]
        return ok(get_manager().request_parse(text, categories, task, action))

    def _handle_ai_remove(self) -> dict:
        return ok(get_manager().remove())
