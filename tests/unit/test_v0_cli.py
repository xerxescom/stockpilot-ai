"""验证 V0 新增 CLI 子命令（research / baseline）行为与 UTF-8 输出。"""

import json
from pathlib import Path

from stockpilot.cli import main


def test_cli_baseline_outputs_valid_json(capsys) -> None:
    code = main(
        [
            "baseline",
            "--snapshot",
            "tests/fixtures/v0_snapshot",
            "--as-of",
            "2026-08-20T20:30:00+08:00",
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["snapshot_id"] == "snap-v0-demo-20260820"
    assert data["baseline_summary"]["selected_count"] == 3


def test_cli_research_offline_demo_writes_reports(tmp_path: Path, capsys) -> None:
    out_dir = tmp_path / "cli_demo"
    code = main(
        [
            "research",
            "--snapshot",
            "tests/fixtures/v0_snapshot",
            "--as-of",
            "2026-08-20T20:30:00+08:00",
            "--mode",
            "offline-demo",
            "--output",
            str(out_dir),
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    summary = json.loads(captured.out)
    assert summary["status"] == "completed"
    assert (out_dir / "report.md").is_file()
    assert (out_dir / "report.json").is_file()


def test_cli_research_hitl_pause_and_resume(tmp_path: Path, capsys) -> None:
    out_dir = tmp_path / "cli_hitl"
    cp_db = tmp_path / "cli_cp.sqlite"

    code_pause = main(
        [
            "research",
            "--snapshot",
            "tests/fixtures/v0_snapshot",
            "--as-of",
            "2026-08-20T20:30:00+08:00",
            "--mode",
            "offline-demo",
            "--thread-id",
            "cli-hitl-1",
            "--checkpoint-db",
            str(cp_db),
            "--require-review",
            "--output",
            str(out_dir),
        ]
    )
    assert code_pause == 0
    paused = json.loads(capsys.readouterr().out)
    assert paused["status"] == "awaiting_review"
    assert paused["thread_id"] == "cli-hitl-1"
    assert paused["interrupt_payload"]["selected_symbols"] == ["600001", "600002", "000001"]
    assert not (out_dir / "report.md").exists()

    code_resume = main(
        [
            "resume",
            "--thread-id",
            "cli-hitl-1",
            "--checkpoint-db",
            str(cp_db),
            "--decision",
            "drop_symbols",
            "--drop-symbols",
            "600002",
            "--reviewer",
            "cli-user",
            "--note",
            "剔除600002",
        ]
    )
    assert code_resume == 0
    resumed = json.loads(capsys.readouterr().out)
    assert resumed["status"] == "completed"
    assert resumed["selected_symbols"] == ["600001", "000001"]
    assert resumed["human_review"]["decision"] == "drop_symbols"
    assert (out_dir / "report.md").is_file()
