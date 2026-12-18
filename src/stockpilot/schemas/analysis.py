"""Evidence Agent 执行记录与失败降级契约。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from stockpilot.schemas.evidence import NewsAnalysis, ToolCallTrace


class AgentExecutionRecord(BaseModel):
    """单只标的 Evidence Agent 的完整执行轨迹、校验与降级结果。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^[0-9]{6}$")
    status: Literal["ok", "degraded", "failed"]
    analysis: NewsAnalysis | None = None
    fallback_summary: str | None = None
    tool_calls: list[ToolCallTrace] = Field(default_factory=list)
    validation_errors: list[str] = Field(default_factory=list)
    repair_attempts: int = Field(default=0, ge=0)
    first_pass_valid: bool = False
    degradation_reason: str | None = None
    elapsed_ms: float = Field(default=0.0, ge=0.0)
    model_name: str
    mode: Literal["offline-demo", "live"]
