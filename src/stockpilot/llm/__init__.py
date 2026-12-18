"""LLM 模型提供方封装与离线确定性模拟模型。"""

from stockpilot.llm.fake import FakeResearchChatModel
from stockpilot.llm.models import build_chat_model

__all__ = ["FakeResearchChatModel", "build_chat_model"]
