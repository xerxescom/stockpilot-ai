"""LangGraph 显式状态定义：严格保持精简可序列化，禁止放入行情大表、数据库连接或密钥。"""

from typing import Any, Literal, TypedDict


class ResearchState(TypedDict, total=False):
    """V0 盘后研究状态图状态契约。"""

    # 不可变运行参数
    run_id: str
    thread_id: str
    snapshot_dir: str
    as_of: str
    strategy_version: str
    mode: Literal["offline-demo", "live"]
    model_provider: str | None
    model_name: str | None
    max_candidates: int
    min_score: float
    output_dir: str | None
    db_url: str | None
    fake_scenario: str
    require_human_review: bool

    # 节点流转增量状态
    snapshot_meta: dict[str, Any]
    market_regime: dict[str, Any]
    screener_result: dict[str, Any]
    selected_symbols: list[str]
    candidate_records: list[dict[str, Any]]
    validated_candidates: list[dict[str, Any]]
    evidence_catalog: dict[str, dict[str, Any]]
    human_review: dict[str, Any] | None
    interrupt_payload: dict[str, Any] | None
    report_payload: dict[str, Any]
    report_paths: dict[str, str]
    status: Literal[
        "completed",
        "empty_watchlist",
        "degraded",
        "failed",
        "awaiting_review",
        "rejected",
    ]
    failure_reason: str | None
    node_trace: list[dict[str, Any]]
