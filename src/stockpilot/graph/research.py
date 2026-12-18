"""LangGraph 节点实现与编排：load_snapshot -> screen -> research -> validate -> emit。"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import sessionmaker

from stockpilot.agents.evidence import run_evidence_agent
from stockpilot.data.announcements import filter_visible_announcements
from stockpilot.data.snapshots import FrozenSnapshot, SnapshotIntegrityError, load_snapshot
from stockpilot.graph.state import ResearchState
from stockpilot.llm.fake import FakeResearchChatModel
from stockpilot.llm.models import build_chat_model
from stockpilot.reporting.markdown import render_markdown_report
from stockpilot.services.market import compute_market_regime
from stockpilot.services.screener import ScreenerConfig, screen_candidates
from stockpilot.storage.db import create_engine_and_init, ingest_snapshot, record_research_run
from stockpilot.tools.context import ToolRuntimeContext
from stockpilot.validation import BEIJING


def _parse_as_of(raw_as_of: str) -> datetime:
    dt = datetime.fromisoformat(raw_as_of)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("as_of 必须显式包含时区信息")
    return dt


def _append_trace(
    state: ResearchState, node: str, status: str, detail: str
) -> list[dict[str, Any]]:
    trace = list(state.get("node_trace") or [])
    trace.append({"node": node, "status": status, "detail": detail})
    return trace


def build_research_graph(chat_model: BaseChatModel | None = None):
    """构建带内存 Checkpointer 的 V0 显式状态图。"""

    def load_snapshot_node(state: ResearchState) -> dict[str, Any]:
        snap_dir = Path(state["snapshot_dir"])
        try:
            as_of = _parse_as_of(state["as_of"])
            snapshot: FrozenSnapshot = load_snapshot(snap_dir)
            if as_of > snapshot.manifest.as_of:
                raise ValueError(
                    f"请求截点 {as_of.isoformat()} 晚于快照上限 "
                    f"{snapshot.manifest.as_of.isoformat()}"
                )
        except (SnapshotIntegrityError, ValueError, OSError) as exc:
            reason = f"SNAPSHOT_LOAD_FAILED: {exc}"
            return {
                "status": "failed",
                "failure_reason": reason,
                "node_trace": _append_trace(state, "load_snapshot", "failed", reason),
            }

        meta = {
            "snapshot_id": snapshot.manifest.snapshot_id,
            "collection_mode": snapshot.manifest.collection_mode,
            "universe_version": snapshot.manifest.universe_version,
            "transform_version": snapshot.manifest.transform_version,
            "as_of": snapshot.manifest.as_of.isoformat(),
            "date_start": snapshot.manifest.date_start.isoformat(),
            "date_end": snapshot.manifest.date_end.isoformat(),
            "warnings": snapshot.manifest.warnings,
        }
        return {
            "snapshot_meta": meta,
            "node_trace": _append_trace(
                state,
                "load_snapshot",
                "ok",
                f"已校验并加载快照 {snapshot.manifest.snapshot_id}",
            ),
        }

    def deterministic_screen_node(state: ResearchState) -> dict[str, Any]:
        snapshot = load_snapshot(Path(state["snapshot_dir"]))
        as_of = _parse_as_of(state["as_of"])
        as_of_date = as_of.astimezone(BEIJING).date()

        regime = compute_market_regime(
            snapshot.index_bars,
            snapshot.bars_by_symbol,
            as_of_date=as_of_date,
            index_symbol=snapshot.manifest.index_symbol,
        )
        cfg = ScreenerConfig(
            strategy_version=state.get("strategy_version", "rule-v1"),
            max_candidates=state.get("max_candidates", 3),
            min_score=state.get("min_score", 50.0),
        )
        screener_res = screen_candidates(snapshot, as_of_date=as_of_date, config=cfg)
        selected = [item.symbol for item in screener_res.selected]

        if not selected:
            return {
                "market_regime": regime.model_dump(mode="json"),
                "screener_result": screener_res.model_dump(mode="json"),
                "selected_symbols": [],
                "status": "empty_watchlist",
                "node_trace": _append_trace(
                    state,
                    "deterministic_screen",
                    "empty",
                    "无标的通过确定性规则门槛，输出空名单",
                ),
            }

        return {
            "market_regime": regime.model_dump(mode="json"),
            "screener_result": screener_res.model_dump(mode="json"),
            "selected_symbols": selected,
            "node_trace": _append_trace(
                state,
                "deterministic_screen",
                "ok",
                f"规则筛出 {len(selected)} 只候选：{', '.join(selected)}",
            ),
        }

    def research_candidates_node(state: ResearchState) -> dict[str, Any]:
        snapshot = load_snapshot(Path(state["snapshot_dir"]))
        as_of = _parse_as_of(state["as_of"])
        selected = state.get("selected_symbols") or []
        mode = state.get("mode", "offline-demo")

        active_model: BaseChatModel
        if chat_model is not None:
            active_model = chat_model
        elif mode == "live":
            active_model = build_chat_model(
                provider=state.get("model_provider"),
                model_name=state.get("model_name"),
            )
        else:
            active_model = FakeResearchChatModel(
                scenario=state.get("fake_scenario", "auto"),
            )

        ctx = ToolRuntimeContext(
            snapshot=snapshot,
            as_of=as_of,
            allowed_symbols=frozenset(selected),
        )
        records = [
            run_evidence_agent(sym, ctx, active_model, mode=mode).model_dump(mode="json")
            for sym in selected
        ]

        # 收集合法可见公告元数据供报告直接展示引用原文
        visible, _ = filter_visible_announcements(snapshot.announcements, as_of=as_of)
        catalog = {
            item.evidence_id: {
                "evidence_id": item.evidence_id,
                "symbol": item.symbol,
                "title": item.title,
                "source": item.source,
                "published_at": item.published_at.isoformat(),
                "first_observed_at": item.first_observed_at.isoformat(),
                "excerpt": item.excerpt,
            }
            for item in visible
            if item.symbol in ctx.allowed_symbols
        }

        return {
            "candidate_records": records,
            "evidence_catalog": catalog,
            "node_trace": _append_trace(
                state,
                "research_candidates",
                "ok",
                f"完成 {len(records)} 只候选标的的 Evidence Agent 串行取证",
            ),
        }

    def validate_and_synthesize_node(state: ResearchState) -> dict[str, Any]:
        records = state.get("candidate_records") or []
        degraded_count = sum(1 for r in records if r.get("status") != "ok")
        final_status = "degraded" if degraded_count > 0 else "completed"

        return {
            "validated_candidates": records,
            "status": final_status,  # type: ignore[typeddict-item]
            "node_trace": _append_trace(
                state,
                "validate_and_synthesize",
                final_status,
                f"校验完成：正常 {len(records) - degraded_count} 只，降级/失败 {degraded_count} 只",
            ),
        }

    def _finalize_outputs(state: ResearchState, *, final_node_name: str) -> dict[str, Any]:
        records = state.get("validated_candidates") or []
        model_name = (
            records[0].get("model_name", "fake-research-v1")
            if records
            else (
                "fake-research-v1"
                if state.get("mode", "offline-demo") == "offline-demo"
                else "live"
            )
        )
        trace = _append_trace(
            state,
            final_node_name,
            state.get("status", "completed"),
            "生成最终研究报告与账本记录",
        )
        payload: dict[str, Any] = {
            "run_id": state["run_id"],
            "status": state.get("status", "completed"),
            "failure_reason": state.get("failure_reason"),
            "mode": state.get("mode", "offline-demo"),
            "model_name": model_name,
            "as_of": state["as_of"],
            "strategy_version": state.get("strategy_version", "rule-v1"),
            "snapshot_meta": state.get("snapshot_meta"),
            "market_regime": state.get("market_regime"),
            "screener_result": state.get("screener_result"),
            "selected_symbols": state.get("selected_symbols") or [],
            "validated_candidates": records,
            "evidence_catalog": state.get("evidence_catalog") or {},
            "node_trace": trace,
        }

        report_paths: dict[str, str] = {}
        out_dir_raw = state.get("output_dir")
        if out_dir_raw:
            out_dir = Path(out_dir_raw)
            out_dir.mkdir(parents=True, exist_ok=True)
            json_path = out_dir / "report.json"
            md_path = out_dir / "report.md"
            json_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            md_path.write_text(render_markdown_report(payload), encoding="utf-8")
            report_paths = {"json": str(json_path), "markdown": str(md_path)}

        db_url = state.get("db_url")
        if db_url and state.get("status") != "failed":
            snapshot = load_snapshot(Path(state["snapshot_dir"]))
            engine = create_engine_and_init(db_url)
            try:
                sf = sessionmaker(bind=engine, expire_on_commit=False)
                ingest_snapshot(sf, snapshot)
                record_research_run(
                    sf,
                    run_id=state["run_id"],
                    snapshot_id=snapshot.manifest.snapshot_id,
                    as_of=_parse_as_of(state["as_of"]),
                    strategy_version=state.get("strategy_version", "rule-v1"),
                )
            finally:
                engine.dispose()

        return {
            "report_payload": payload,
            "report_paths": report_paths,
            "node_trace": trace,
        }

    def emit_report_node(state: ResearchState) -> dict[str, Any]:
        return _finalize_outputs(state, final_node_name="emit_report")

    def record_failure_node(state: ResearchState) -> dict[str, Any]:
        return _finalize_outputs(state, final_node_name="record_failure")

    def _route_after_load(state: ResearchState) -> str:
        return "record_failure" if state.get("status") == "failed" else "deterministic_screen"

    def _route_after_screen(state: ResearchState) -> str:
        return "emit_report" if state.get("status") == "empty_watchlist" else "research_candidates"

    builder = StateGraph(ResearchState)
    builder.add_node("load_snapshot", load_snapshot_node)
    builder.add_node("deterministic_screen", deterministic_screen_node)
    builder.add_node("research_candidates", research_candidates_node)
    builder.add_node("validate_and_synthesize", validate_and_synthesize_node)
    builder.add_node("emit_report", emit_report_node)
    builder.add_node("record_failure", record_failure_node)

    builder.add_edge(START, "load_snapshot")
    builder.add_conditional_edges(
        "load_snapshot",
        _route_after_load,
        {"record_failure": "record_failure", "deterministic_screen": "deterministic_screen"},
    )
    builder.add_conditional_edges(
        "deterministic_screen",
        _route_after_screen,
        {"emit_report": "emit_report", "research_candidates": "research_candidates"},
    )
    builder.add_edge("research_candidates", "validate_and_synthesize")
    builder.add_edge("validate_and_synthesize", "emit_report")
    builder.add_edge("emit_report", END)
    builder.add_edge("record_failure", END)

    return builder.compile(checkpointer=MemorySaver())


def run_research_workflow(
    *,
    snapshot_dir: Path,
    as_of: str,
    mode: str = "offline-demo",
    model_provider: str | None = None,
    model_name: str | None = None,
    max_candidates: int = 3,
    min_score: float = 50.0,
    output_dir: Path | None = None,
    db_url: str | None = None,
    chat_model: BaseChatModel | None = None,
    fake_scenario: str = "auto",
    run_id: str | None = None,
) -> ResearchState:
    """执行一次完整的 V0 LangGraph 盘后研究运行并返回终态。"""
    rid = run_id or str(uuid4())
    graph = build_research_graph(chat_model=chat_model)
    initial_state: ResearchState = {
        "run_id": rid,
        "snapshot_dir": str(snapshot_dir),
        "as_of": as_of,
        "strategy_version": "rule-v1",
        "mode": mode,  # type: ignore[typeddict-item]
        "model_provider": model_provider,
        "model_name": model_name,
        "max_candidates": max_candidates,
        "min_score": min_score,
        "output_dir": str(output_dir) if output_dir else None,
        "db_url": db_url,
        "fake_scenario": fake_scenario,
        "node_trace": [],
    }
    config = {"configurable": {"thread_id": rid}}
    final_state: ResearchState = graph.invoke(initial_state, config=config)
    return final_state
