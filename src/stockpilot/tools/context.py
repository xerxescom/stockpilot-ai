"""工具运行时上下文：由系统注入截点、快照与允许标的，模型无权覆写。"""

from dataclasses import dataclass, field
from datetime import datetime

from stockpilot.data.snapshots import FrozenSnapshot
from stockpilot.schemas.evidence import ToolCallTrace


@dataclass(frozen=True)
class ToolRuntimeContext:
    """强约束工具执行边界，防止模型通过工具参数突破时间截点或越界访问。"""

    snapshot: FrozenSnapshot
    as_of: datetime
    allowed_symbols: frozenset[str]
    max_bars_window: int = 60
    call_log: list[ToolCallTrace] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.as_of.tzinfo is None or self.as_of.utcoffset() is None:
            raise ValueError("ToolRuntimeContext.as_of 必须包含显式时区")
        if self.as_of > self.snapshot.manifest.as_of:
            raise ValueError("运行截点不得晚于快照自身允许的最大截点")
        if self.max_bars_window <= 0:
            raise ValueError("max_bars_window 必须大于 0")
