"""Markdown 研究报告渲染器：清晰展示运行模式、规则对照、可追溯证据链与失败状态。"""

from typing import Any


def render_markdown_report(payload: dict[str, Any]) -> str:
    """将结构化研究报告字典渲染为可读 Markdown 文档。"""
    mode = payload.get("mode", "offline-demo")
    model_name = payload.get("model_name", "unknown")
    status = payload.get("status", "unknown")
    run_id = payload.get("run_id", "-")
    snapshot_meta = payload.get("snapshot_meta") or {}
    as_of = payload.get("as_of", "-")
    strategy_version = payload.get("strategy_version", "-")

    mode_banner = (
        "离线演示模式（使用确定性模拟模型，零网络/零外部密钥，仅用于工程验证）"
        if mode == "offline-demo"
        else f"在线真实模型模式（Model: `{model_name}`）"
    )

    lines: list[str] = [
        "# StockPilot AI 盘后研究报告（V0）",
        "",
        f"> **运行模式**：{mode_banner}",
        "> **边界声明**：本报告仅用于盘后研究取证与工程演示，不构成任何投资或买卖建议。",
        "",
        "## 1. 运行元信息",
        "",
        "| 字段 | 值 |",
        "| --- | --- |",
        f"| Run ID | `{run_id}` |",
        f"| 终态状态 | `{status}` |",
        f"| Snapshot ID | `{snapshot_meta.get('snapshot_id', '-')}` |",
        f"| 采集模式 | `{snapshot_meta.get('collection_mode', '-')}` |",
        f"| 时间截点 (`as_of`) | `{as_of}` |",
        f"| 策略版本 | `{strategy_version}` |",
        "",
    ]

    if status == "failed":
        lines.extend(
            [
                "## 2. 失败说明",
                "",
                f"本次研究因关键前置检查未通过而中止："
                f"**{payload.get('failure_reason', '未知错误')}**",
                "",
                "系统按安全边界拒绝生成任何候选建议或伪造结论。",
                "",
            ]
        )
        _append_node_trace(lines, payload.get("node_trace") or [])
        return "\n".join(lines)

    warnings = snapshot_meta.get("warnings") or []
    if warnings:
        lines.append("### 快照声明与提示")
        lines.append("")
        for warn in warnings:
            lines.append(f"- {warn}")
        lines.append("")

    regime = payload.get("market_regime") or {}
    lines.extend(
        [
            "## 2. 市场背景（确定性统计）",
            "",
            f"- 基准指数：`{regime.get('index_symbol', '-')}` | "
            f"市场状态：`{regime.get('regime', 'unavailable')}`",
            f"- 指数近20日涨跌：{_fmt_pct(regime.get('index_return_20d'))} | "
            f"20日波动率：{_fmt_pct(regime.get('index_volatility_20d'))} | "
            f"上涨家数占比：{_fmt_pct(regime.get('advancing_ratio'))}",
            "",
        ]
    )

    screener = payload.get("screener_result") or {}
    selected = screener.get("selected") or []
    candidates = payload.get("validated_candidates") or []
    cand_by_sym = {item["symbol"]: item for item in candidates}

    lines.extend(
        [
            "## 3. 规则基线 vs Agent 研究对照",
            "",
        ]
    )

    if status == "rejected":
        lines.append("> **人工审核拒绝**：本次研究在人工审核环节被拒绝发布，不输出最终推荐标的。")
        lines.append("")

    if not selected:
        lines.append(
            f"> **空名单说明**：{screener.get('empty_reason', '无满足确定性筛选条件标的。')}"
        )
        lines.append("")
    else:
        lines.extend(
            [
                "| 排名 | 标的 | 规则得分 | MA5 / MA20 | ATR14 | Agent 状态 | 评估结论 | 把握度 |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in selected:
            sym = item["symbol"]
            ind = item.get("indicators") or {}
            cand = cand_by_sym.get(sym, {})
            analysis = cand.get("analysis") or {}
            ag_status = cand.get("status", "rejected" if status == "rejected" else "-")
            assessment = (
                analysis.get("assessment", "degraded")
                if analysis
                else ("rejected" if status == "rejected" else "degraded")
            )
            conf = (
                f"{analysis['confidence']:.2f} (未校准)"
                if isinstance(analysis.get("confidence"), (int, float))
                else "-"
            )
            lines.append(
                f"| {item['rank']} | `{sym}` | {item['score']:.2f} | "
                f"{ind.get('ma5', '-')} / {ind.get('ma20', '-')} | {ind.get('atr14', '-')} | "
                f"`{ag_status}` | `{assessment}` | {conf} |"
            )
        lines.append("")

    if candidates:
        lines.extend(["## 4. 候选标的证据明细", ""])
        evidence_index = payload.get("evidence_catalog") or {}
        for cand in candidates:
            sym = cand["symbol"]
            lines.append(f"### `{sym}`（执行状态：`{cand.get('status')}`）")
            lines.append("")
            analysis = cand.get("analysis")
            if analysis is None:
                lines.append(f"- **降级原因**：`{cand.get('degradation_reason', 'unknown')}`")
                lines.append(f"- **降级摘要**：{cand.get('fallback_summary', '-')}")
            else:
                lines.append(f"- **综合研判**：{analysis.get('summary')}")
                lines.append(
                    f"- **评估结论**：`{analysis.get('assessment')}` | "
                    f"证据把握度：`{analysis.get('confidence')}` "
                    f"(`{analysis.get('confidence_kind')}`)"
                )
                claims = analysis.get("claims") or []
                if claims:
                    lines.append("- **带证据引用的论断**：")
                    for cl in claims:
                        eids = ", ".join(f"`{eid}`" for eid in cl.get("evidence_ids", []))
                        lines.append(f"  - [{cl.get('stance')}] {cl.get('claim')} （来源：{eids}）")
                        for eid in cl.get("evidence_ids", []):
                            meta = evidence_index.get(eid)
                            if meta:
                                lines.append(
                                    f"    - `{eid}`《{meta['title']}》 | "
                                    f"来源：`{meta['source']}` | "
                                    f"发布：`{meta['published_at']}` | "
                                    f"首次观察：`{meta['first_observed_at']}`"
                                )
                                lines.append(f"    - 摘录：{meta['excerpt']}")
                conflicts = analysis.get("conflicts") or []
                if conflicts:
                    lines.append("- **发现的冲突**：")
                    for cf in conflicts:
                        lines.append(f"  - {cf}")
                missing = analysis.get("missing_evidence") or []
                if missing:
                    lines.append("- **缺失证据/未知项**：")
                    for ms in missing:
                        lines.append(f"  - {ms}")

            traces = cand.get("tool_calls") or []
            lines.append(f"- **只读工具调用轨迹**（共 {len(traces)} 次）：")
            for tr in traces:
                lines.append(
                    f"  - Step {tr['step']}: `{tr['tool_name']}`({tr['arguments']}) "
                    f"-> `{tr['status']}`"
                    + (f" [{tr['error_code']}]" if tr.get("error_code") else "")
                )
            lines.append("")

    excluded = screener.get("excluded") or []
    if excluded:
        lines.extend(
            [
                "## 5. 确定性规则剔除/未入选名单",
                "",
                "| 标的 | 规则得分 | 原因码 | 说明 |",
                "| --- | --- | --- | --- |",
            ]
        )
        for ex in excluded:
            sc = f"{ex['score']:.2f}" if isinstance(ex.get("score"), (int, float)) else "-"
            codes = ", ".join(f"`{c}`" for c in ex.get("reason_codes", []))
            lines.append(f"| `{ex['symbol']}` | {sc} | {codes} | {ex.get('details', '')} |")
        lines.append("")

    human_review = payload.get("human_review")
    if human_review:
        kept = ", ".join(f"`{s}`" for s in (human_review.get("kept_symbols") or [])) or "无"
        dropped = ", ".join(f"`{s}`" for s in (human_review.get("dropped_symbols") or [])) or "无"
        note = human_review.get("note") or "（无）"
        lines.extend(
            [
                "## 人工审核记录",
                "",
                f"- 审核决策：`{human_review.get('decision')}` | "
                f"审核人：`{human_review.get('reviewer')}` | "
                f"时间：`{human_review.get('reviewed_at')}`",
                f"- 保留标的：{kept} | 剔除标的：{dropped}",
                f"- 审核备注：{note}",
                "",
            ]
        )

    _append_node_trace(lines, payload.get("node_trace") or [])
    return "\n".join(lines)


def _fmt_pct(value: object) -> str:
    if isinstance(value, (int, float)):
        return f"{value:.2%}"
    return "-"


def _append_node_trace(lines: list[str], node_trace: list[dict[str, Any]]) -> None:
    if not node_trace:
        return
    lines.extend(["## 6. LangGraph 节点执行轨迹", ""])
    for step in node_trace:
        lines.append(
            f"- `{step.get('node')}` -> status=`{step.get('status')}` | {step.get('detail', '')}"
        )
    lines.append("")
