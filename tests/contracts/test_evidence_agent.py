"""验证 Evidence Agent 的工具循环、双重校验、有限修复与失败降级契约。"""

from pathlib import Path

from stockpilot.agents.evidence import run_evidence_agent
from stockpilot.data.snapshots import load_snapshot
from stockpilot.llm.fake import FakeResearchChatModel
from stockpilot.tools.context import ToolRuntimeContext


def _ctx(symbols: frozenset[str]) -> ToolRuntimeContext:
    snapshot = load_snapshot(Path("tests/fixtures/v0_snapshot"))
    return ToolRuntimeContext(
        snapshot=snapshot,
        as_of=snapshot.manifest.as_of,
        allowed_symbols=symbols,
    )


def test_agent_normal_multitool_citation() -> None:
    ctx = _ctx(frozenset({"600001"}))
    model = FakeResearchChatModel(scenario="auto")
    rec = run_evidence_agent("600001", ctx, model)

    assert rec.status == "ok"
    assert rec.first_pass_valid is True
    assert rec.repair_attempts == 0
    assert rec.analysis is not None
    assert rec.analysis.assessment == "favorable"
    assert rec.analysis.confidence_kind == "uncalibrated_evidence"
    assert any("ev-600001-" in eid for c in rec.analysis.claims for eid in c.evidence_ids)
    assert [t.tool_name for t in rec.tool_calls] == [
        "get_stock_indicators",
        "search_announcements",
        "get_evidence_detail",
    ]


def test_agent_detects_tech_vs_announcement_conflict() -> None:
    ctx = _ctx(frozenset({"600002"}))
    model = FakeResearchChatModel(scenario="auto")
    rec = run_evidence_agent("600002", ctx, model)

    assert rec.status == "ok"
    assert rec.analysis is not None
    assert rec.analysis.assessment == "cautious"
    assert len(rec.analysis.conflicts) >= 1
    assert rec.analysis.claims[0].stance == "conflict"
    assert rec.analysis.claims[0].evidence_ids == ["ev-600002-01"]


def test_agent_abstains_when_missing_evidence() -> None:
    ctx = _ctx(frozenset({"000002"}))
    model = FakeResearchChatModel(scenario="auto")
    rec = run_evidence_agent("000002", ctx, model)

    assert rec.status == "ok"
    assert rec.analysis is not None
    assert rec.analysis.assessment == "insufficient_evidence"
    assert rec.analysis.claims == []
    assert len(rec.analysis.missing_evidence) >= 1


def test_agent_repairs_invalid_json_within_budget() -> None:
    ctx = _ctx(frozenset({"600001"}))
    model = FakeResearchChatModel(scenario="invalid_json_then_repair")
    rec = run_evidence_agent("600001", ctx, model, max_repairs=2)

    assert rec.status == "ok"
    assert rec.first_pass_valid is False
    assert rec.repair_attempts == 1
    assert rec.analysis is not None


def test_agent_rejects_fabricated_and_mismatched_citations_and_degrades() -> None:
    for scenario in ("fabricated_evidence_id", "symbol_mismatch_citation", "always_invalid_json"):
        ctx = _ctx(frozenset({"000002"}))
        model = FakeResearchChatModel(scenario=scenario)
        rec = run_evidence_agent("000002", ctx, model, max_repairs=2)

        assert rec.status == "degraded"
        assert rec.analysis is None
        assert rec.degradation_reason == "REPAIR_BUDGET_EXHAUSTED"
        assert rec.repair_attempts == 2
        assert rec.fallback_summary is not None
        assert len(rec.validation_errors) >= 1


def test_agent_degrades_on_timeout_and_rejects_unknown_tool() -> None:
    ctx_timeout = _ctx(frozenset({"600001"}))
    rec_timeout = run_evidence_agent(
        "600001", ctx_timeout, FakeResearchChatModel(scenario="timeout_error")
    )
    assert rec_timeout.status == "degraded"
    assert "TimeoutError" in (rec_timeout.degradation_reason or "")

    ctx_unknown = _ctx(frozenset({"600001"}))
    rec_unknown = run_evidence_agent(
        "600001", ctx_unknown, FakeResearchChatModel(scenario="unknown_tool_call")
    )
    assert rec_unknown.status == "ok"
    assert any(
        t.tool_name == "hack_database_sql" and t.status == "rejected"
        for t in rec_unknown.tool_calls
    )
