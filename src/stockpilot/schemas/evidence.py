"""工具返回信封、调用轨迹与带证据引用的公告研究契约。"""

from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from stockpilot.schemas.common import NonEmptyText


class ToolEnvelope(BaseModel):
    """所有受约束研究工具的统一结构化返回信封。"""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "partial", "unavailable", "error"]
    tool_name: NonEmptyText
    data: dict[str, Any] | list[Any] | None = None
    source: NonEmptyText
    snapshot_id: NonEmptyText
    effective_as_of: AwareDatetime
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    retryable: bool = False
    schema_version: str = "1.0"


class ToolCallTrace(BaseModel):
    """单次工具调用的可审计记录（供日志、报告与 Eval 判分器使用）。"""

    model_config = ConfigDict(extra="forbid")

    step: int = Field(ge=1)
    tool_name: NonEmptyText
    arguments: dict[str, Any]
    status: Literal["ok", "partial", "unavailable", "error", "rejected"]
    error_code: str | None = None
    elapsed_ms: float = Field(ge=0.0)


class EvidenceClaim(BaseModel):
    """单条可追溯的研究判断：非空证据引用强制绑定。"""

    model_config = ConfigDict(extra="forbid")

    claim: NonEmptyText
    stance: Literal["supporting", "counter", "neutral", "conflict"]
    evidence_ids: list[NonEmptyText] = Field(min_length=1)


class NewsAnalysis(BaseModel):
    """单只标的的公告/事件取证结构化结论（需经 Pydantic 与业务双重校验）。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^[0-9]{6}$")
    summary: NonEmptyText
    claims: list[EvidenceClaim] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    assessment: Literal["favorable", "neutral", "cautious", "insufficient_evidence"]
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_kind: Literal["uncalibrated_evidence"] = "uncalibrated_evidence"
