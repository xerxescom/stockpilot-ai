"""验证 20 样本离线 Eval 套件与 CLI eval 子命令。"""

from pathlib import Path

from stockpilot.cli import main
from stockpilot.evaluation.agent_eval import run_eval_suite


def test_v0_eval_20_suite_passes_all_gates(tmp_path: Path) -> None:
    out = tmp_path / "eval_report.json"
    report = run_eval_suite(Path("evals/cases/v0_eval_20.json"), output_path=out)
    assert out.is_file()
    assert report["passed_all_gates"] is True
    assert report["metrics"]["overall_case_pass_rate"] == {
        "passed": 20,
        "total": 20,
        "rate": 1.0,
    }
    assert report["metrics"]["pit_leakage_block_rate"]["rate"] == 1.0
    assert report["metrics"]["degradation_compliance_rate"]["rate"] == 1.0


def test_cli_eval_command_succeeds(tmp_path: Path, capsys) -> None:
    out = tmp_path / "cli_eval.json"
    code = main(["eval", "--suite", "evals/cases/v0_eval_20.json", "--output", str(out)])
    assert code == 0
    captured = capsys.readouterr()
    assert "PASS" in captured.out
    assert "20 / 20" in captured.out
