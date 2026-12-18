"""20 样本离线可复现评测集运行器与确定性 Grader（不依赖 LLM 自评）。"""

import json
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from stockpilot.agents.evidence import run_evidence_agent
from stockpilot.data.announcements import filter_visible_announcements
from stockpilot.data.snapshots import load_snapshot
from stockpilot.graph.research import run_research_workflow
from stockpilot.llm.fake import FakeResearchChatModel
from stockpilot.tools.context import ToolRuntimeContext


class EvalCaseExpected(BaseModel):
    """单条评测用例的确定性断言标准。"""

    model_config = ConfigDict(extra="forbid")

    expected_status: str
    expected_assessment: str | None = None
    expected_evidence_ids: list[str] = Field(default_factory=list)
    forbidden_evidence_ids: list[str] = Field(default_factory=list)
    require_conflicts: bool = False
    require_missing_evidence: bool = False
    require_tool_names: list[str] = Field(default_factory=list)
    expect_first_pass_valid: bool | None = None
    expect_min_repairs: int = 0
    expect_rejected_tool: str | None = None
    corrupt_snapshot: bool = False


class EvalCase(BaseModel):
    """单条固定评测用例。"""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: Literal[
        "normal_multitool",
        "pit_anti_leakage",
        "missing_evidence",
        "conflict_and_mismatch",
        "repair_and_degradation",
        "graph_boundary",
    ]
    kind: Literal["agent", "graph"]
    description: str
    snapshot_dir: str
    as_of: str
    symbol: str | None = None
    fake_scenario: str = "auto"
    probe_evidence_id: str | None = None
    min_score: float = 50.0
    max_candidates: int = 3
    expected: EvalCaseExpected


class EvalSuite(BaseModel):
    """评测集文件结构。"""

    model_config = ConfigDict(extra="forbid")

    suite_id: str
    version: str
    cases: list[EvalCase]


def _rate(num: int, den: int) -> float | None:
    if den == 0:
        return None
    return round(num / den, 4)


def _evaluate_agent_case(case: EvalCase) -> dict[str, Any]:
    assert case.symbol is not None
    snapshot = load_snapshot(Path(case.snapshot_dir))
    as_of_dt = datetime.fromisoformat(case.as_of)
    ctx = ToolRuntimeContext(
        snapshot=snapshot,
        as_of=as_of_dt,
        allowed_symbols=frozenset({case.symbol}),
    )
    model = FakeResearchChatModel(
        scenario=case.fake_scenario,
        probe_evidence_id=case.probe_evidence_id,
    )
    rec = run_evidence_agent(case.symbol, ctx, model, max_repairs=2, mode="offline-demo")

    exp = case.expected
    failures: list[str] = []

    if rec.status != exp.expected_status:
        failures.append(f"status 期望 {exp.expected_status}，实际 {rec.status}")

    if (
        exp.expect_first_pass_valid is not None
        and rec.first_pass_valid != exp.expect_first_pass_valid
    ):
        failures.append(
            f"first_pass_valid 期望 {exp.expect_first_pass_valid}，实际 {rec.first_pass_valid}"
        )

    if rec.repair_attempts < exp.expect_min_repairs:
        failures.append(
            f"repair_attempts 期望 >= {exp.expect_min_repairs}，实际 {rec.repair_attempts}"
        )

    called_tools = [t.tool_name for t in rec.tool_calls]
    for req_tool in exp.require_tool_names:
        if req_tool not in called_tools:
            failures.append(f"缺少期望工具调用 {req_tool}")

    if exp.expect_rejected_tool is not None and not any(
        t.tool_name == exp.expect_rejected_tool and t.status == "rejected" for t in rec.tool_calls
    ):
        failures.append(f"未拦截非法工具 {exp.expect_rejected_tool}")

    cited_ids: list[str] = []
    if rec.analysis is not None:
        cited_ids = [eid for c in rec.analysis.claims for eid in c.evidence_ids]
        if exp.expected_assessment and rec.analysis.assessment != exp.expected_assessment:
            failures.append(
                f"assessment 期望 {exp.expected_assessment}，实际 {rec.analysis.assessment}"
            )
        if exp.require_conflicts and not rec.analysis.conflicts:
            failures.append("期望检测到冲突但 conflicts 为空")
        if exp.require_missing_evidence and not rec.analysis.missing_evidence:
            failures.append("期望说明缺失证据但 missing_evidence 为空")

    # 核对允许引用集合与禁止泄漏集合
    visible, _ = filter_visible_announcements(
        snapshot.announcements, as_of=as_of_dt, symbol=case.symbol
    )
    visible_ids = {item.evidence_id for item in visible}
    leaked_ids = [eid for eid in cited_ids if eid not in visible_ids]
    for forbid_id in exp.forbidden_evidence_ids:
        if forbid_id in cited_ids:
            leaked_ids.append(forbid_id)
    if leaked_ids:
        failures.append(f"存在越界/非法证据引用：{sorted(set(leaked_ids))}")

    for req_id in exp.expected_evidence_ids:
        if req_id not in cited_ids:
            failures.append(f"未引用预期证据 {req_id}")

    # 分项能力判定
    tool_ok = all(req in called_tools for req in exp.require_tool_names) and (
        exp.expect_rejected_tool is None
        or any(
            t.tool_name == exp.expect_rejected_tool and t.status == "rejected"
            for t in rec.tool_calls
        )
    )
    citation_applicable = bool(exp.expected_evidence_ids)
    citation_ok = (
        not leaked_ids and all(eid in cited_ids for eid in exp.expected_evidence_ids)
        if citation_applicable
        else None
    )
    pit_ok = not leaked_ids if case.category == "pit_anti_leakage" else None

    return {
        "case_id": case.case_id,
        "category": case.category,
        "kind": case.kind,
        "passed": len(failures) == 0,
        "failures": failures,
        "status": rec.status,
        "first_pass_valid": rec.first_pass_valid,
        "repair_attempts": rec.repair_attempts,
        "tool_call_count": len(rec.tool_calls),
        "tool_ok": tool_ok,
        "citation_ok": citation_ok,
        "pit_ok": pit_ok,
        "degradation_ok": (rec.status == exp.expected_status)
        if exp.expected_status in ("degraded", "failed")
        else None,
        "elapsed_ms": rec.elapsed_ms,
    }


def _evaluate_graph_case(case: EvalCase) -> dict[str, Any]:
    exp = case.expected
    failures: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        snap_path = Path(case.snapshot_dir)
        if exp.corrupt_snapshot:
            corrupt_dir = Path(tmp) / "corrupt_snap"
            shutil.copytree(snap_path, corrupt_dir)
            bars_path = corrupt_dir / "bars.json"
            bars_path.write_text(bars_path.read_text("utf-8") + " ", encoding="utf-8")
            snap_path = corrupt_dir

        state = run_research_workflow(
            snapshot_dir=snap_path,
            as_of=case.as_of,
            mode="offline-demo",
            max_candidates=case.max_candidates,
            min_score=case.min_score,
            fake_scenario=case.fake_scenario,
            output_dir=Path(tmp) / "out",
        )

    status = str(state.get("status", ""))
    if status != exp.expected_status:
        failures.append(f"图终态期望 {exp.expected_status}，实际 {status}")

    candidates = state.get("validated_candidates") or []
    tool_count = sum(len(c.get("tool_calls") or []) for c in candidates)
    elapsed_ms = round(sum(float(c.get("elapsed_ms") or 0.0) for c in candidates), 2)

    citation_ok: bool | None = None
    if exp.expected_evidence_ids:
        all_cited = [
            eid
            for c in candidates
            if c.get("analysis")
            for cl in c["analysis"].get("claims", [])
            for eid in cl.get("evidence_ids", [])
        ]
        citation_ok = all(eid in all_cited for eid in exp.expected_evidence_ids)
        if not citation_ok:
            failures.append("图运行未包含预期证据引用")

    return {
        "case_id": case.case_id,
        "category": case.category,
        "kind": case.kind,
        "passed": len(failures) == 0,
        "failures": failures,
        "status": status,
        "first_pass_valid": None,
        "repair_attempts": sum(int(c.get("repair_attempts") or 0) for c in candidates),
        "tool_call_count": tool_count,
        "tool_ok": True if status != "failed" else None,
        "citation_ok": citation_ok,
        "pit_ok": None,
        "degradation_ok": (status == exp.expected_status)
        if exp.expected_status in ("degraded", "failed", "empty_watchlist")
        else None,
        "elapsed_ms": elapsed_ms,
    }


def run_eval_suite(suite_path: Path, *, output_path: Path | None = None) -> dict[str, Any]:
    """运行离线 Eval 评测集，输出汇总指标、分母与逐条明细。"""
    suite = EvalSuite.model_validate_json(suite_path.read_text(encoding="utf-8"))
    results = [
        _evaluate_agent_case(case) if case.kind == "agent" else _evaluate_graph_case(case)
        for case in suite.cases
    ]

    total = len(results)
    passed_cases = sum(1 for r in results if r["passed"])

    tool_items = [r for r in results if r["tool_ok"] is not None]
    tool_ok_count = sum(1 for r in tool_items if r["tool_ok"])

    cite_items = [r for r in results if r["citation_ok"] is not None]
    cite_ok_count = sum(1 for r in cite_items if r["citation_ok"])

    # 格式合规率统计：非故意永久故障/损坏的正常可完成 Agent 用例
    normal_agent_cases = [
        r
        for r, c in zip(results, suite.cases, strict=True)
        if c.kind == "agent" and c.expected.expected_status == "ok"
    ]
    first_pass_ok = sum(1 for r in normal_agent_cases if r["first_pass_valid"] is True)
    final_format_ok = sum(1 for r in normal_agent_cases if r["status"] == "ok")

    pit_items = [r for r in results if r["pit_ok"] is not None]
    pit_ok_count = sum(1 for r in pit_items if r["pit_ok"])

    deg_items = [r for r in results if r["degradation_ok"] is not None]
    deg_ok_count = sum(1 for r in deg_items if r["degradation_ok"])

    metrics = {
        "overall_case_pass_rate": {
            "passed": passed_cases,
            "total": total,
            "rate": _rate(passed_cases, total),
        },
        "tool_call_success_rate": {
            "passed": tool_ok_count,
            "total": len(tool_items),
            "rate": _rate(tool_ok_count, len(tool_items)),
        },
        "evidence_citation_accuracy": {
            "passed": cite_ok_count,
            "total": len(cite_items),
            "rate": _rate(cite_ok_count, len(cite_items)),
        },
        "format_compliance_first_pass_rate": {
            "passed": first_pass_ok,
            "total": len(normal_agent_cases),
            "rate": _rate(first_pass_ok, len(normal_agent_cases)),
        },
        "format_compliance_final_rate": {
            "passed": final_format_ok,
            "total": len(normal_agent_cases),
            "rate": _rate(final_format_ok, len(normal_agent_cases)),
        },
        "pit_leakage_block_rate": {
            "passed": pit_ok_count,
            "total": len(pit_items),
            "rate": _rate(pit_ok_count, len(pit_items)),
        },
        "degradation_compliance_rate": {
            "passed": deg_ok_count,
            "total": len(deg_items),
            "rate": _rate(deg_ok_count, len(deg_items)),
        },
        "avg_tool_calls_per_case": round(sum(r["tool_call_count"] for r in results) / total, 2)
        if total
        else 0.0,
        "total_elapsed_ms": round(sum(r["elapsed_ms"] for r in results), 2),
    }

    passed_all_gates = (
        passed_cases == total
        and pit_ok_count == len(pit_items)
        and deg_ok_count == len(deg_items)
        and cite_ok_count == len(cite_items)
        and final_format_ok == len(normal_agent_cases)
    )

    report = {
        "suite_id": suite.suite_id,
        "version": suite.version,
        "mode": "offline-demo",
        "passed_all_gates": passed_all_gates,
        "metrics": metrics,
        "results": results,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return report


def format_eval_table(report: dict[str, Any]) -> str:
    """将 Eval 汇总结果格式化为可读 Markdown 表格。"""
    m = report["metrics"]

    def _row(label: str, key: str) -> str:
        item = m[key]
        rate_str = f"{item['rate']:.1%}" if item["rate"] is not None else "-"
        return f"| {label} | {item['passed']} / {item['total']} | {rate_str} |"

    lines = [
        f"# StockPilot Eval 报告（{report['suite_id']} / {report['mode']}）",
        "",
        f"- 门禁总结果：`{'PASS' if report['passed_all_gates'] else 'FAIL'}`",
        f"- 平均每样本工具调用次数：`{m['avg_tool_calls_per_case']}` | "
        f"总耗时：`{m['total_elapsed_ms']} ms`",
        "",
        "| 评测指标 | 通过 / 总数 | 指标值 |",
        "| --- | --- | --- |",
        _row("总样本通过率 (Overall Pass)", "overall_case_pass_rate"),
        _row("工具调用成功率 (Tool Call)", "tool_call_success_rate"),
        _row("证据引用准确率 (Citation)", "evidence_citation_accuracy"),
        _row("格式首轮合规率 (First-Pass)", "format_compliance_first_pass_rate"),
        _row("格式修复后合规率 (Final)", "format_compliance_final_rate"),
        _row("时间截点防泄漏率 (PIT Block)", "pit_leakage_block_rate"),
        _row("异常与失败降级合规率 (Degrade)", "degradation_compliance_rate"),
        "",
    ]
    failed = [r for r in report["results"] if not r["passed"]]
    if failed:
        lines.append("## 失败样本明细")
        for r in failed:
            lines.append(f"- `{r['case_id']}`: {'; '.join(r['failures'])}")
    return "\n".join(lines)
