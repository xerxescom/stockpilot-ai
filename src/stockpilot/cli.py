"""命令行入口：负责参数、文件读取和输出，不承担具体的研究校验规则。

示例：
- stockpilot validate tests/fixtures/research_input.json
- stockpilot fetch-daily examples/daily_bars_request.json
- stockpilot research --snapshot tests/fixtures/v0_snapshot --as-of 2026-08-20T20:30:00+08:00
- stockpilot baseline --snapshot tests/fixtures/v0_snapshot --as-of 2026-08-20T20:30:00+08:00
- stockpilot eval --suite evals/cases/v0_eval_20.json
"""

import argparse
import json
import sys
from datetime import datetime
from io import TextIOWrapper
from pathlib import Path

from stockpilot.config import get_log_level
from stockpilot.logging import configure_logging, log_validation
from stockpilot.schemas.common import DataQualityIssue
from stockpilot.validation import BEIJING, make_result, validate_input


def _ensure_utf8_stdout() -> None:
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")


def _run_baseline(args: argparse.Namespace) -> int:
    from stockpilot.data.calendar import TradingCalendar
    from stockpilot.data.snapshots import SnapshotIntegrityError, load_snapshot
    from stockpilot.evaluation.labels import compute_observation_labels
    from stockpilot.evaluation.metrics import summarize_baseline
    from stockpilot.services.market import compute_market_regime
    from stockpilot.services.screener import ScreenerConfig, screen_candidates

    try:
        as_of = datetime.fromisoformat(args.as_of)
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise ValueError("as-of 必须包含显式时区")
        snapshot = load_snapshot(args.snapshot)
        as_of_date = as_of.astimezone(BEIJING).date()
        calendar = TradingCalendar.from_dates(snapshot.calendar_dates)
        regime = compute_market_regime(
            snapshot.index_bars,
            snapshot.bars_by_symbol,
            as_of_date=as_of_date,
            index_symbol=snapshot.manifest.index_symbol,
        )
        cfg = ScreenerConfig(min_score=args.min_score, max_candidates=args.max_candidates)
        screener = screen_candidates(snapshot, as_of_date=as_of_date, config=cfg)
        labels = {
            c.symbol: compute_observation_labels(
                snapshot, c.symbol, trade_date=as_of_date, calendar=calendar
            )
            for c in screener.selected
        }
        payload = {
            "snapshot_id": snapshot.manifest.snapshot_id,
            "as_of": as_of.isoformat(),
            "market_regime": regime.model_dump(mode="json"),
            "screener": screener.model_dump(mode="json"),
            "baseline_summary": summarize_baseline(screener, labels),
        }
    except (SnapshotIntegrityError, ValueError, OSError) as exc:
        _ensure_utf8_stdout()
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    _ensure_utf8_stdout()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _run_research(args: argparse.Namespace) -> int:
    from stockpilot.graph.research import run_research_workflow

    try:
        state = run_research_workflow(
            snapshot_dir=args.snapshot,
            as_of=args.as_of,
            mode=args.mode,
            model_provider=args.provider,
            model_name=args.model,
            max_candidates=args.max_candidates,
            min_score=args.min_score,
            output_dir=args.output,
            db_url=args.db_url,
            thread_id=args.thread_id,
            checkpoint_db=args.checkpoint_db,
            require_human_review=args.require_review,
        )
    except Exception as exc:
        _ensure_utf8_stdout()
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    summary = {
        "run_id": state.get("run_id"),
        "thread_id": state.get("thread_id"),
        "status": state.get("status"),
        "mode": state.get("mode"),
        "selected_symbols": state.get("selected_symbols", []),
        "report_paths": state.get("report_paths", {}),
        "failure_reason": state.get("failure_reason"),
    }
    if state.get("status") == "awaiting_review":
        summary["interrupt_payload"] = state.get("interrupt_payload")
    _ensure_utf8_stdout()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if state.get("status") == "failed" else 0


def _run_resume(args: argparse.Namespace) -> int:
    from stockpilot.graph.research import resume_research_workflow

    try:
        if args.decision is not None:
            drop_list = (
                [s.strip() for s in args.drop_symbols.split(",") if s.strip()]
                if args.drop_symbols
                else []
            )
            decision_payload: dict[str, object] | None = {
                "decision": args.decision,
                "drop_symbols": drop_list,
                "reviewer": args.reviewer,
                "note": args.note,
            }
        else:
            if args.drop_symbols:
                raise ValueError("--drop-symbols 必须配合 --decision drop_symbols 使用")
            decision_payload = None

        state = resume_research_workflow(
            thread_id=args.thread_id,
            decision=decision_payload,
            checkpoint_db=args.checkpoint_db,
        )
    except Exception as exc:
        _ensure_utf8_stdout()
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    summary = {
        "run_id": state.get("run_id"),
        "thread_id": state.get("thread_id"),
        "status": state.get("status"),
        "mode": state.get("mode"),
        "selected_symbols": state.get("selected_symbols", []),
        "report_paths": state.get("report_paths", {}),
        "human_review": state.get("human_review"),
        "failure_reason": state.get("failure_reason"),
    }
    if state.get("status") == "awaiting_review":
        summary["interrupt_payload"] = state.get("interrupt_payload")
    _ensure_utf8_stdout()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if state.get("status") == "failed" else 0


def _run_eval(args: argparse.Namespace) -> int:
    from stockpilot.evaluation.agent_eval import format_eval_table, run_eval_suite

    report = run_eval_suite(args.suite, output_path=args.output)
    _ensure_utf8_stdout()
    print(format_eval_table(report))
    return 0 if report.get("passed_all_gates", False) else 1


def main(argv: list[str] | None = None) -> int:
    """分发子命令：0=成功，1=校验失败或无可用行情，2=输入/本地操作错误。"""
    parser = argparse.ArgumentParser(description="StockPilot input validation and V0 research CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_parser = subparsers.add_parser("validate", help="Validate a UTF-8 research JSON file")
    validate_parser.add_argument("path", type=Path)

    fetch_parser = subparsers.add_parser(
        "fetch-daily", help="Fetch one stock's historical daily bars"
    )
    fetch_parser.add_argument("path", type=Path)

    research_parser = subparsers.add_parser(
        "research", help="Run V0 LangGraph research workflow on a frozen snapshot"
    )
    research_parser.add_argument("--snapshot", type=Path, required=True)
    research_parser.add_argument("--as-of", type=str, required=True)
    research_parser.add_argument("--mode", choices=["offline-demo", "live"], default="offline-demo")
    research_parser.add_argument("--provider", type=str, default=None)
    research_parser.add_argument("--model", type=str, default=None)
    research_parser.add_argument("--max-candidates", type=int, default=3)
    research_parser.add_argument("--min-score", type=float, default=50.0)
    research_parser.add_argument("--output", type=Path, default=None)
    research_parser.add_argument("--db-url", type=str, default=None)
    research_parser.add_argument("--thread-id", type=str, default=None)
    research_parser.add_argument("--checkpoint-db", type=Path, default=None)
    research_parser.add_argument("--require-review", action="store_true", default=False)

    resume_parser = subparsers.add_parser(
        "resume", help="Resume an interrupted or failed LangGraph workflow from SQLite checkpoint"
    )
    resume_parser.add_argument("--thread-id", type=str, required=True)
    resume_parser.add_argument("--checkpoint-db", type=Path, required=True)
    resume_parser.add_argument(
        "--decision", choices=["approve", "drop_symbols", "reject"], default=None
    )
    resume_parser.add_argument("--drop-symbols", type=str, default=None)
    resume_parser.add_argument("--reviewer", type=str, default="analyst")
    resume_parser.add_argument("--note", type=str, default="")

    baseline_parser = subparsers.add_parser(
        "baseline", help="Run deterministic rule screener and observation baseline"
    )
    baseline_parser.add_argument("--snapshot", type=Path, required=True)
    baseline_parser.add_argument("--as-of", type=str, required=True)
    baseline_parser.add_argument("--max-candidates", type=int, default=3)
    baseline_parser.add_argument("--min-score", type=float, default=50.0)

    eval_parser = subparsers.add_parser("eval", help="Run deterministic offline evaluation suite")
    eval_parser.add_argument("--suite", type=Path, required=True)
    eval_parser.add_argument("--output", type=Path, default=None)

    args = parser.parse_args(argv)

    try:
        logger = configure_logging(get_log_level())
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.command == "fetch-daily":
        from stockpilot.data.cli import run_fetch

        return run_fetch(args.path, logger)

    if args.command == "baseline":
        return _run_baseline(args)

    if args.command == "research":
        return _run_research(args)

    if args.command == "resume":
        return _run_resume(args)

    if args.command == "eval":
        return _run_eval(args)

    try:
        raw_json = args.path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        result = make_result(
            None,
            [
                DataQualityIssue(
                    issue_id="issue-1",
                    field="$",
                    category="io",
                    code="INPUT_READ_ERROR",
                    message="无法读取 UTF-8 输入文件，请检查路径、权限与编码",
                )
            ],
        )
        exit_code = 2
    else:
        result = validate_input(raw_json)
        exit_code = 0 if result["status"] == "valid" else 1

    _ensure_utf8_stdout()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    log_validation(logger, result)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
