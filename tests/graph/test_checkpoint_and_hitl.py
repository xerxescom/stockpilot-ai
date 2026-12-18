"""验证 SQLite 持久化 Checkpointer 断点续跑与 HITL（interrupt/Command）人工审核路径。"""

from pathlib import Path

import pytest
from pydantic import ValidationError

import stockpilot.graph.research as research_mod
from stockpilot.graph.research import (
    HumanReviewDecision,
    resume_research_workflow,
    run_research_workflow,
)

SNAPSHOT_DIR = Path("tests/fixtures/v0_snapshot")
AS_OF = "2026-08-20T20:30:00+08:00"


def test_sqlite_checkpointer_crash_recovery_skips_completed_nodes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cp_db = tmp_path / "checkpoints.sqlite"
    out_dir = tmp_path / "out_recover"
    ledger_db = tmp_path / "ledger.db"

    screen_calls = 0
    orig_screen = research_mod.screen_candidates

    def counting_screen(*args, **kwargs):
        nonlocal screen_calls
        screen_calls += 1
        return orig_screen(*args, **kwargs)

    render_calls = 0
    orig_render = research_mod.render_markdown_report

    def flaky_render(payload):
        nonlocal render_calls
        render_calls += 1
        if render_calls == 1:
            raise RuntimeError("simulated disk crash during emit_report")
        return orig_render(payload)

    monkeypatch.setattr(research_mod, "screen_candidates", counting_screen)
    monkeypatch.setattr(research_mod, "render_markdown_report", flaky_render)

    with pytest.raises(RuntimeError, match="simulated disk crash"):
        run_research_workflow(
            snapshot_dir=SNAPSHOT_DIR,
            as_of=AS_OF,
            mode="offline-demo",
            thread_id="crash-rec-1",
            checkpoint_db=cp_db,
            output_dir=out_dir,
            db_url=f"sqlite:///{ledger_db.as_posix()}",
        )

    assert screen_calls == 1
    assert cp_db.is_file()
    assert not (out_dir / "report.md").exists()

    # 从同一 SQLite Checkpointer 打开新实例续跑，不应重跑已完成的前置筛选节点
    resumed = resume_research_workflow(
        thread_id="crash-rec-1",
        checkpoint_db=cp_db,
        decision=None,
    )
    assert resumed["status"] == "completed"
    assert resumed["thread_id"] == "crash-rec-1"
    assert screen_calls == 1
    assert [step["node"] for step in resumed["node_trace"]] == [
        "load_snapshot",
        "deterministic_screen",
        "research_candidates",
        "validate_and_synthesize",
        "emit_report",
    ]
    assert (out_dir / "report.md").is_file()
    assert (out_dir / "report.json").is_file()
    assert ledger_db.is_file()


def test_hitl_approve_cross_instance_resume(tmp_path: Path) -> None:
    cp_db = tmp_path / "hitl_approve.sqlite"
    out_dir = tmp_path / "out_approve"
    ledger_db = tmp_path / "ledger_approve.db"

    paused = run_research_workflow(
        snapshot_dir=SNAPSHOT_DIR,
        as_of=AS_OF,
        mode="offline-demo",
        thread_id="hitl-approve-1",
        checkpoint_db=cp_db,
        output_dir=out_dir,
        db_url=f"sqlite:///{ledger_db.as_posix()}",
        require_human_review=True,
    )
    assert paused["status"] == "awaiting_review"
    assert paused["thread_id"] == "hitl-approve-1"
    assert paused["interrupt_payload"] is not None
    assert paused["interrupt_payload"]["selected_symbols"] == ["600001", "600002", "000001"]
    assert paused["interrupt_payload"]["allowed_decisions"] == [
        "approve",
        "drop_symbols",
        "reject",
    ]
    # 挂起阶段尚未执行 emit_report，不能提前落盘报告或写入账本
    assert not (out_dir / "report.md").exists()
    assert not ledger_db.exists()

    resumed = resume_research_workflow(
        thread_id="hitl-approve-1",
        checkpoint_db=cp_db,
        decision={"decision": "approve", "reviewer": "qa-lead", "note": "证据链完整"},
    )
    assert resumed["status"] == "completed"
    assert resumed["selected_symbols"] == ["600001", "600002", "000001"]
    assert resumed["human_review"]["decision"] == "approve"
    assert resumed["human_review"]["reviewer"] == "qa-lead"
    assert [step["node"] for step in resumed["node_trace"]] == [
        "load_snapshot",
        "deterministic_screen",
        "research_candidates",
        "validate_and_synthesize",
        "human_review",
        "emit_report",
    ]
    md_text = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "人工审核记录" in md_text
    assert "qa-lead" in md_text
    assert ledger_db.is_file()


def test_hitl_drop_symbols_subset_empty_and_unknown_guard(tmp_path: Path) -> None:
    cp_subset = tmp_path / "hitl_subset.sqlite"
    out_subset = tmp_path / "out_subset"
    paused = run_research_workflow(
        snapshot_dir=SNAPSHOT_DIR,
        as_of=AS_OF,
        thread_id="hitl-drop-subset",
        checkpoint_db=cp_subset,
        output_dir=out_subset,
        require_human_review=True,
    )
    assert paused["status"] == "awaiting_review"

    # 尝试剔除未入选标的，必须被确定性规则拦截且不破坏现有检查点
    with pytest.raises(ValueError, match="不允许操作未入选标的"):
        resume_research_workflow(
            thread_id="hitl-drop-subset",
            checkpoint_db=cp_subset,
            decision={"decision": "drop_symbols", "drop_symbols": ["999999"]},
        )

    resumed_subset = resume_research_workflow(
        thread_id="hitl-drop-subset",
        checkpoint_db=cp_subset,
        decision={
            "decision": "drop_symbols",
            "drop_symbols": ["600002"],
            "reviewer": "pm",
            "note": "人工剔除600002",
        },
    )
    assert resumed_subset["status"] == "completed"
    assert resumed_subset["selected_symbols"] == ["600001", "000001"]
    assert [c["symbol"] for c in resumed_subset["validated_candidates"]] == ["600001", "000001"]
    assert resumed_subset["human_review"]["dropped_symbols"] == ["600002"]
    assert (out_subset / "report.md").is_file()

    # 全部剔除后应转为空名单终态
    cp_empty = tmp_path / "hitl_empty.sqlite"
    run_research_workflow(
        snapshot_dir=SNAPSHOT_DIR,
        as_of=AS_OF,
        thread_id="hitl-drop-all",
        checkpoint_db=cp_empty,
        require_human_review=True,
    )
    resumed_empty = resume_research_workflow(
        thread_id="hitl-drop-all",
        checkpoint_db=cp_empty,
        decision={"decision": "drop_symbols", "drop_symbols": ["600001", "600002", "000001"]},
    )
    assert resumed_empty["status"] == "empty_watchlist"
    assert resumed_empty["selected_symbols"] == []
    assert resumed_empty["validated_candidates"] == []


def test_hitl_reject_path(tmp_path: Path) -> None:
    cp_db = tmp_path / "hitl_reject.sqlite"
    out_dir = tmp_path / "out_reject"

    paused = run_research_workflow(
        snapshot_dir=SNAPSHOT_DIR,
        as_of=AS_OF,
        thread_id="hitl-reject-1",
        checkpoint_db=cp_db,
        output_dir=out_dir,
        require_human_review=True,
    )
    assert paused["status"] == "awaiting_review"

    resumed = resume_research_workflow(
        thread_id="hitl-reject-1",
        checkpoint_db=cp_db,
        decision={"decision": "reject", "reviewer": "risk-officer", "note": "市场波动过大"},
    )
    assert resumed["status"] == "rejected"
    assert resumed["selected_symbols"] == []
    assert resumed["validated_candidates"] == []
    assert resumed["human_review"]["decision"] == "reject"
    md_text = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "人工审核拒绝" in md_text
    assert "市场波动过大" in md_text


def test_resume_missing_thread_raises_clear_error(tmp_path: Path) -> None:
    cp_db = tmp_path / "empty.sqlite"
    with pytest.raises(ValueError, match="未找到 thread_id=missing-thread 对应的检查点"):
        resume_research_workflow(thread_id="missing-thread", checkpoint_db=cp_db)


def test_human_review_decision_validation() -> None:
    with pytest.raises(ValidationError):
        HumanReviewDecision(decision="drop_symbols", drop_symbols=[])
    with pytest.raises(ValidationError):
        HumanReviewDecision(decision="approve", drop_symbols=["600001"])
