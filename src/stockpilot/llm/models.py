"""真实 ChatModel 构造器：按配置选择提供方，密钥只读取环境变量且不写入日志。"""

import os

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI


def build_chat_model(
    *,
    provider: str | None = None,
    model_name: str | None = None,
    timeout: float = 30.0,
) -> BaseChatModel:
    """根据 provider/model 构造 LangChain ChatModel。

    支持：
    - deepseek: 读取 DEEPSEEK_API_KEY（默认模型 deepseek-chat）
    - ollama: 本地 OpenAI 兼容端点（默认 http://127.0.0.1:11434/v1，默认模型 qwen3:14b）
    - openai: 读取 OPENAI_API_KEY
    """
    chosen_provider = (provider or os.environ.get("STOCKPILOT_LLM_PROVIDER", "deepseek")).lower()

    if chosen_provider == "deepseek":
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            raise ValueError("启用 live 模式且 provider=deepseek 时，必须设置 DEEPSEEK_API_KEY")
        base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
        model = model_name or os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
        return ChatOpenAI(
            model=model,
            api_key=api_key,  # type: ignore[arg-type]
            base_url=base_url,
            temperature=0.0,
            timeout=timeout,
            max_retries=1,
        )

    if chosen_provider == "ollama":
        base_url = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
        model = model_name or os.environ.get("OLLAMA_MODEL", "qwen3:14b")
        return ChatOpenAI(
            model=model,
            api_key="ollama-local",  # type: ignore[arg-type]
            base_url=base_url,
            temperature=0.0,
            timeout=timeout,
            max_retries=1,
        )

    if chosen_provider == "openai":
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise ValueError("启用 live 模式且 provider=openai 时，必须设置 OPENAI_API_KEY")
        model = model_name or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        return ChatOpenAI(
            model=model,
            api_key=api_key,  # type: ignore[arg-type]
            temperature=0.0,
            timeout=timeout,
            max_retries=1,
        )

    raise ValueError(f"不支持的 LLM 提供方: {chosen_provider}")
