"""单只股票的 Evidence Agent：有界工具调用、双重校验、有限修复与失败降级。"""

import json
import re
from time import perf_counter
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import ValidationError

from stockpilot.data.announcements import filter_visible_announcements
from stockpilot.prompts.evidence import EVIDENCE_SYSTEM_PROMPT
from stockpilot.schemas.analysis import AgentExecutionRecord
from stockpilot.schemas.evidence import NewsAnalysis, ToolCallTrace
from stockpilot.tools.context import ToolRuntimeContext
from stockpilot.tools.research_tools import build_research_tools
from stockpilot.validation import BEIJING


def _extract_json_text(raw: str) -> str:
    """剥离可能存在的外层 Markdown 代码块标记，保留纯 JSON 候选文本。"""
    stripped = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", stripped, flags=re.DOTALL)
    if fence_match:
        return fence_match.group(1).strip()
    return stripped


def validate_news_analysis_business_rules(
    analysis: NewsAnalysis,
    *,
    symbol: str,
    ctx: ToolRuntimeContext,
) -> list[str]:
    """业务规则校验：检查标的归属、证据存在性、时间截点合规与空论断一致性。"""
    errors: list[str] = []
    if analysis.symbol != symbol:
        errors.append(f"SYMBOL_MISMATCH: 输出 symbol={analysis.symbol} 与目标 {symbol} 不一致")

    visible, _ = filter_visible_announcements(
        ctx.snapshot.announcements,
        as_of=ctx.as_of,
        symbol=symbol,
    )
    valid_ids = {item.evidence_id for item in visible}

    for idx, claim in enumerate(analysis.claims):
        for ev_id in claim.evidence_ids:
            if ev_id not in valid_ids:
                errors.append(
                    f"INVALID_EVIDENCE_REF: claims[{idx}] 引用的 {ev_id} "
                    "不存在、晚于研究截点或不属于该标的"
                )

    if not analysis.claims:
        if analysis.assessment != "insufficient_evidence":
            errors.append(
                "EMPTY_CLAIMS_ASSESSMENT_MISMATCH: "
                "claims 为空时 assessment 必须为 insufficient_evidence"
            )
        if not analysis.missing_evidence:
            errors.append(
                "EMPTY_CLAIMS_MISSING_REASON: claims 为空时必须填写 missing_evidence 说明原因"
            )

    return errors


def _build_fallback_summary(
    symbol: str,
    tool_calls: list[ToolCallTrace],
    reason: str,
) -> str:
    ok_tools = [t.tool_name for t in tool_calls if t.status == "ok"]
    return (
        f"标的 {symbol} 的 Agent 取证未通过完整校验或执行超时，已降级处理（原因：{reason}）。"
        f"本次已记录只读工具调用 {len(tool_calls)} 次（成功：{', '.join(ok_tools) or '无'}），"
        "未输出未经核验的模型结论。"
    )


def run_evidence_agent(
    symbol: str,
    ctx: ToolRuntimeContext,
    chat_model: BaseChatModel,
    *,
    max_tool_calls: int = 6,
    max_repairs: int = 2,
    mode: Literal["offline-demo", "live"] = "offline-demo",
) -> AgentExecutionRecord:
    """运行单只股票的 Evidence Agent 并返回可审计的执行记录。"""
    start = perf_counter()
    model_name = getattr(
        chat_model,
        "model_identifier",
        getattr(chat_model, "model_name", getattr(chat_model, "model", "unknown")),
    )
    if symbol not in ctx.allowed_symbols:
        return AgentExecutionRecord(
            symbol=symbol,
            status="failed",
            fallback_summary=f"标的 {symbol} 不在本次运行允许的研究范围内。",
            validation_errors=["SYMBOL_NOT_ALLOWED"],
            degradation_reason="SYMBOL_NOT_ALLOWED",
            elapsed_ms=round((perf_counter() - start) * 1000, 2),
            model_name=str(model_name),
            mode=mode,
        )

    tools = build_research_tools(ctx)
    tool_map = {t.name: t for t in tools}
    bound_model = chat_model.bind_tools(tools)
    start_log_idx = len(ctx.call_log)

    as_of_bj = ctx.as_of.astimezone(BEIJING).isoformat()
    messages: list[BaseMessage] = [
        SystemMessage(content=EVIDENCE_SYSTEM_PROMPT),
        HumanMessage(
            content=(
                f"请对股票 {symbol} 进行盘后取证研究。\n"
                f"本次研究截止时间（as_of）：{as_of_bj}；"
                f"快照 ID：{ctx.snapshot.manifest.snapshot_id}。\n"
                "请先通过工具获取指标与公告证据，再输出符合约束的 JSON。"
            )
        ),
    ]

    local_tool_traces: list[ToolCallTrace] = []
    seen_calls: set[tuple[str, str]] = set()
    tool_call_count = 0
    repair_attempts = 0
    validation_errors: list[str] = []
    first_pass_valid = False

    def _collect_traces() -> list[ToolCallTrace]:
        # 合并成功进入 tool 的记录与被外层循环直接拦截的未知/重复调用记录
        return [*ctx.call_log[start_log_idx:], *local_tool_traces]

    max_turns = max_tool_calls + max_repairs + 4
    for _ in range(max_turns):
        try:
            response = bound_model.invoke(messages)
        except Exception as exc:
            all_traces = _collect_traces()
            reason = f"MODEL_INVOCATION_ERROR: {type(exc).__name__}"
            return AgentExecutionRecord(
                symbol=symbol,
                status="degraded",
                analysis=None,
                fallback_summary=_build_fallback_summary(symbol, all_traces, reason),
                tool_calls=all_traces,
                validation_errors=[*validation_errors, reason],
                repair_attempts=repair_attempts,
                first_pass_valid=first_pass_valid,
                degradation_reason=reason,
                elapsed_ms=round((perf_counter() - start) * 1000, 2),
                model_name=str(model_name),
                mode=mode,
            )

        if not isinstance(response, AIMessage):
            response = AIMessage(content=str(response))
        messages.append(response)

        # 情况 A：模型请求调用工具
        if response.tool_calls:
            for call in response.tool_calls:
                tool_name = str(call.get("name", ""))
                raw_args = call.get("args", {})
                args_dict: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
                call_id = str(call.get("id") or f"call_{tool_call_count + 1}")

                if tool_call_count >= max_tool_calls:
                    err = json.dumps(
                        {
                            "status": "error",
                            "error_code": "MAX_TOOL_CALLS_EXCEEDED",
                            "message": (
                                f"已达到工具调用上限 {max_tool_calls}，请立即输出最终 JSON。"
                            ),
                        },
                        ensure_ascii=False,
                    )
                    local_tool_traces.append(
                        ToolCallTrace(
                            step=len(_collect_traces()) + 1,
                            tool_name=tool_name or "unknown",
                            arguments=args_dict,
                            status="rejected",
                            error_code="MAX_TOOL_CALLS_EXCEEDED",
                            elapsed_ms=0.0,
                        )
                    )
                    messages.append(ToolMessage(content=err, tool_call_id=call_id, name=tool_name))
                    continue

                if tool_name not in tool_map:
                    tool_call_count += 1
                    err = json.dumps(
                        {
                            "status": "error",
                            "error_code": "UNKNOWN_TOOL",
                            "message": (
                                f"工具 {tool_name} 不在允许白名单内，可用工具：{list(tool_map)}"
                            ),
                        },
                        ensure_ascii=False,
                    )
                    local_tool_traces.append(
                        ToolCallTrace(
                            step=len(_collect_traces()) + 1,
                            tool_name=tool_name or "unknown",
                            arguments=args_dict,
                            status="rejected",
                            error_code="UNKNOWN_TOOL",
                            elapsed_ms=0.0,
                        )
                    )
                    messages.append(ToolMessage(content=err, tool_call_id=call_id, name=tool_name))
                    continue

                dedup_key = (tool_name, json.dumps(args_dict, sort_keys=True, ensure_ascii=False))
                if dedup_key in seen_calls:
                    tool_call_count += 1
                    err = json.dumps(
                        {
                            "status": "error",
                            "error_code": "DUPLICATE_TOOL_CALL",
                            "message": "禁止重复发起完全相同的工具请求，请依据已有结果继续。",
                        },
                        ensure_ascii=False,
                    )
                    local_tool_traces.append(
                        ToolCallTrace(
                            step=len(_collect_traces()) + 1,
                            tool_name=tool_name,
                            arguments=args_dict,
                            status="rejected",
                            error_code="DUPLICATE_TOOL_CALL",
                            elapsed_ms=0.0,
                        )
                    )
                    messages.append(ToolMessage(content=err, tool_call_id=call_id, name=tool_name))
                    continue

                seen_calls.add(dedup_key)
                tool_call_count += 1
                try:
                    output_str = str(tool_map[tool_name].invoke(args_dict))
                except Exception as exc:
                    output_str = json.dumps(
                        {
                            "status": "error",
                            "error_code": "TOOL_EXECUTION_ERROR",
                            "message": f"工具参数或执行错误：{type(exc).__name__}",
                        },
                        ensure_ascii=False,
                    )
                    local_tool_traces.append(
                        ToolCallTrace(
                            step=len(_collect_traces()) + 1,
                            tool_name=tool_name,
                            arguments=args_dict,
                            status="error",
                            error_code="TOOL_EXECUTION_ERROR",
                            elapsed_ms=0.0,
                        )
                    )
                messages.append(
                    ToolMessage(content=output_str, tool_call_id=call_id, name=tool_name)
                )
            continue

        # 情况 B：模型给出最终文本，进行 Pydantic 结构校验 + 业务规则校验
        raw_content = (
            response.content if isinstance(response.content, str) else json.dumps(response.content)
        )
        json_text = _extract_json_text(raw_content)

        round_errors: list[str] = []
        parsed_analysis: NewsAnalysis | None = None
        try:
            parsed_analysis = NewsAnalysis.model_validate_json(json_text)
        except ValidationError as exc:
            round_errors.append(
                "SCHEMA_VALIDATION_ERROR: "
                + "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            )
        else:
            round_errors.extend(
                validate_news_analysis_business_rules(parsed_analysis, symbol=symbol, ctx=ctx)
            )

        if not round_errors and parsed_analysis is not None:
            if repair_attempts == 0:
                first_pass_valid = True
            all_traces = _collect_traces()
            return AgentExecutionRecord(
                symbol=symbol,
                status="ok",
                analysis=parsed_analysis,
                tool_calls=all_traces,
                validation_errors=validation_errors,
                repair_attempts=repair_attempts,
                first_pass_valid=first_pass_valid,
                elapsed_ms=round((perf_counter() - start) * 1000, 2),
                model_name=str(model_name),
                mode=mode,
            )

        validation_errors.extend(round_errors)
        if repair_attempts < max_repairs:
            repair_attempts += 1
            messages.append(
                HumanMessage(
                    content=(
                        "你的输出校验未通过，请修正以下问题并仅输出合法的纯 JSON：\n"
                        + "\n".join(f"- {err}" for err in round_errors)
                    )
                )
            )
            continue

        # 修复次数耗尽 -> 优雅降级
        all_traces = _collect_traces()
        reason = "REPAIR_BUDGET_EXHAUSTED"
        return AgentExecutionRecord(
            symbol=symbol,
            status="degraded",
            analysis=None,
            fallback_summary=_build_fallback_summary(symbol, all_traces, reason),
            tool_calls=all_traces,
            validation_errors=validation_errors,
            repair_attempts=repair_attempts,
            first_pass_valid=False,
            degradation_reason=reason,
            elapsed_ms=round((perf_counter() - start) * 1000, 2),
            model_name=str(model_name),
            mode=mode,
        )

    all_traces = _collect_traces()
    reason = "MAX_AGENT_TURNS_EXCEEDED"
    return AgentExecutionRecord(
        symbol=symbol,
        status="degraded",
        analysis=None,
        fallback_summary=_build_fallback_summary(symbol, all_traces, reason),
        tool_calls=all_traces,
        validation_errors=[*validation_errors, reason],
        repair_attempts=repair_attempts,
        first_pass_valid=first_pass_valid,
        degradation_reason=reason,
        elapsed_ms=round((perf_counter() - start) * 1000, 2),
        model_name=str(model_name),
        mode=mode,
    )
