"""LangGraph Checkpointer 工厂：默认内存 Saver，显式指定路径时启用 SQLite 持久化。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver


@contextmanager
def open_checkpointer(
    checkpoint_db: Path | str | None = None,
) -> Iterator[BaseCheckpointSaver[Any]]:
    """按配置打开 Checkpointer；退出上下文时自动关闭底层 SQLite 连接。"""
    if checkpoint_db is None:
        yield MemorySaver()
        return

    raw = str(checkpoint_db).strip()
    if not raw:
        raise ValueError("checkpoint_db 不能为空字符串")

    if raw != ":memory:":
        Path(raw).parent.mkdir(parents=True, exist_ok=True)

    with SqliteSaver.from_conn_string(raw) as saver:
        saver.setup()
        yield saver
