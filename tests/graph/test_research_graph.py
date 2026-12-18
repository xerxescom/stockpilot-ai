"""验证 LangGraph V0 研究状态图的三条核心路径：正常完成、空名单与快照失败。"""

import json
import shutil
from pathlib import Path

from stockpilot.graph.research import run_research_workflow
from stockpilot.llm.fake import FakeResearchChatModel


def test_graph_happy_path_emits_traceable_reports(tmp_path: Path) -> None:
    out_dir = tmp_path / "out_happy"
    db_file = tmp_path / "ledger.db"
    state = run_research_workflow(
        snapshot_dir=Path("tests/fixtures/v0_snapshot"),
        as_of="2026-08-20T20:30:00+08:00",
        mode="offline-demo",
        output_dir=out_dir,
        db_url=f"sqlite:///{db_file.as_posix()}",
    )

    assert state["status"] == "completed"
    assert state["selected_symbols"] == ["600001", "600002", "000001"]
    assert [step["node"] for step in state["node_trace"]] == [
        "load_snapshot",
        "deterministic_screen",
        "research_candidates",
        "validate_and_synthesize",
        "emit_report",
    ]

    # 确认 State 内不含大行情列表或敏感键
    state_json = json.dumps(state["report_payload"], ensure_ascii=False)
    assert "api_key" not in state_json.lower()

    md_path = out_dir / "report.md"
    json_path = out_dir / "report.json"
    assert md_path.is_file()
    assert json_path.is_file()
    md_text = md_path.read_text(encoding="utf-8")
    assert "离线演示模式" in md_text
    assert "ev-600001-" in md_text
    assert "ev-600002-01" in md_text


def test_graph_empty_watchlist_path(tmp_path: Path) -> None:
    out_dir = tmp_path / "out_empty"
    state = run_research_workflow(
        snapshot_dir=Path("tests/fixtures/v0_snapshot"),
        as_of="2026-08-20T20:30:00+08:00",
        mode="offline-demo",
        min_score=99.9,
        output_dir=out_dir,
    )

    assert state["status"] == "empty_watchlist"
    assert state["selected_symbols"] == []
    assert [step["node"] for step in state["node_trace"]] == [
        "load_snapshot",
        "deterministic_screen",
        "emit_report",
    ]
    md_text = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "空名单说明" in md_text


def test_graph_corrupted_snapshot_fails_cleanly(tmp_path: Path) -> None:
    bad_snap = tmp_path / "bad_snap"
    shutil.copytree("tests/fixtures/v0_snapshot", bad_snap)
    bars_file = bad_snap / "bars.json"
    bars_file.write_text(bars_file.read_text("utf-8") + " ", encoding="utf-8")

    out_dir = tmp_path / "out_fail"
    state = run_research_workflow(
        snapshot_dir=bad_snap,
        as_of="2026-08-20T20:30:00+08:00",
        output_dir=out_dir,
    )

    assert state["status"] == "failed"
    assert "SNAPSHOT_LOAD_FAILED" in (state.get("failure_reason") or "")
    assert [step["node"] for step in state["node_trace"]] == [
        "load_snapshot",
        "record_failure",
    ]
    md_text = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "失败说明" in md_text


def test_graph_marks_degraded_when_agent_model_fails(tmp_path: Path) -> None:
    state = run_research_workflow(
        snapshot_dir=Path("tests/fixtures/v0_snapshot"),
        as_of="2026-08-20T20:30:00+08:00",
        chat_model=FakeResearchChatModel(scenario="timeout_error"),
        output_dir=tmp_path / "out_degraded",
    )
    assert state["status"] == "degraded"
    assert all(c["status"] == "degraded" for c in state["validated_candidates"])
