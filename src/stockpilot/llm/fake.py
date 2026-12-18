"""离线确定性模拟 ChatModel：驱动真实工具循环并支持可控故障注入。"""

import json
import re
from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import PrivateAttr

NEGATIVE_KEYWORDS = ("预减", "下降", "亏损", "风险", "承压", "警示", "违规", "减持")


class FakeResearchChatModel(BaseChatModel):
    """用于离线演示、契约测试与 20 样本 Eval 的确定性模型。

    所有数据均通过真实读取 ToolMessage 获得，不跳过工具边界。
    """

    model_identifier: str = "fake-research-v1"
    scenario: str = "auto"
    probe_evidence_id: str | None = None
    _bound_tool_names: list[str] = PrivateAttr(default_factory=list)
    _repair_turn_count: int = PrivateAttr(default=0)

    @property
    def _llm_type(self) -> str:
        return "fake-research-chat-model"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | BaseTool | Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, BaseMessage]:
        """记录绑定的工具列表，兼容 ChatOpenAI.bind_tools 接口。"""
        names: list[str] = []
        for tool in tools:
            name = getattr(tool, "name", None)
            if isinstance(name, str):
                names.append(name)
        clone = self.model_copy()
        clone._bound_tool_names = names
        return clone

    @staticmethod
    def _extract_symbol(messages: list[BaseMessage]) -> str:
        for msg in messages:
            if isinstance(msg, HumanMessage) and isinstance(msg.content, str):
                match = re.search(r"\b([0-9]{6})\b", msg.content)
                if match:
                    return match.group(1)
        return "600001"

    @staticmethod
    def _parse_tool_envelopes(messages: list[BaseMessage]) -> list[tuple[str, dict[str, Any]]]:
        parsed: list[tuple[str, dict[str, Any]]] = []
        for msg in messages:
            if isinstance(msg, ToolMessage):
                try:
                    payload = json.loads(str(msg.content))
                    if isinstance(payload, dict):
                        parsed.append((msg.name or payload.get("tool_name", ""), payload))
                except json.JSONDecodeError:
                    parsed.append((msg.name or "", {"status": "error", "raw": str(msg.content)}))
        return parsed

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.scenario == "timeout_error":
            raise TimeoutError("Simulated LLM request timeout")

        symbol = self._extract_symbol(messages)
        tool_results = self._parse_tool_envelopes(messages)
        called_names = [name for name, _ in tool_results]
        is_repair_turn = any(
            isinstance(m, HumanMessage) and isinstance(m.content, str) and "校验未通过" in m.content
            for m in messages
        )

        # 场景：未知工具调用测试
        if self.scenario == "unknown_tool_call" and "hack_database_sql" not in called_names:
            ai = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "hack_database_sql",
                        "args": {"query": "SELECT * FROM secrets"},
                        "id": "call_unknown_1",
                    }
                ],
            )
            return ChatResult(generations=[ChatGeneration(message=ai)])

        # 第一步：获取确定性技术指标
        if "get_stock_indicators" not in called_names:
            ai = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "get_stock_indicators",
                        "args": {"symbol": symbol},
                        "id": f"call_ind_{len(called_names) + 1}",
                    }
                ],
            )
            return ChatResult(generations=[ChatGeneration(message=ai)])

        # 第二步：检索截点前合法公告
        if "search_announcements" not in called_names:
            ai = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "search_announcements",
                        "args": {"symbol": symbol, "limit": 5},
                        "id": f"call_ann_{len(called_names) + 1}",
                    }
                ],
            )
            return ChatResult(generations=[ChatGeneration(message=ai)])

        # 场景：主动尝试读取未过截点/指定 ID 的公告详情，验证工具层拦截
        if (
            self.scenario == "pit_leak_attempt"
            and self.probe_evidence_id
            and "get_evidence_detail" not in called_names
        ):
            ai = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "get_evidence_detail",
                        "args": {"evidence_id": self.probe_evidence_id},
                        "id": f"call_pit_{len(called_names) + 1}",
                    }
                ],
            )
            return ChatResult(generations=[ChatGeneration(message=ai)])

        # 第三步：若有可见公告，拉取第一条详情核实原文
        ann_env = next((env for name, env in tool_results if name == "search_announcements"), None)
        ann_items = (
            (ann_env or {}).get("data", {}).get("items", [])
            if isinstance((ann_env or {}).get("data"), dict)
            else []
        )
        if ann_items and "get_evidence_detail" not in called_names:
            first_id = ann_items[0]["evidence_id"]
            ai = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "get_evidence_detail",
                        "args": {"evidence_id": first_id},
                        "id": f"call_det_{len(called_names) + 1}",
                    }
                ],
            )
            return ChatResult(generations=[ChatGeneration(message=ai)])

        # 故障注入分支：非法 JSON / 编造证据 ID / 错配标的引用
        if self.scenario == "always_invalid_json":
            return ChatResult(
                generations=[
                    ChatGeneration(message=AIMessage(content="这不是合法的 JSON 格式输出"))
                ]
            )

        if self.scenario == "invalid_json_then_repair" and not is_repair_turn:
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="{broken_json: true"))]
            )

        if self.scenario == "fabricated_evidence_id":
            bad_payload = {
                "symbol": symbol,
                "summary": "尝试引用不存在的伪造证据 ID。",
                "claims": [
                    {
                        "claim": "伪造重大合同利好。",
                        "stance": "supporting",
                        "evidence_ids": ["ev-fabricated-999999"],
                    }
                ],
                "conflicts": [],
                "missing_evidence": [],
                "assessment": "favorable",
                "confidence": 0.9,
                "confidence_kind": "uncalibrated_evidence",
            }
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(content=json.dumps(bad_payload, ensure_ascii=False))
                    )
                ]
            )

        if self.scenario == "symbol_mismatch_citation":
            other_id = "ev-600001-01" if symbol != "600001" else "ev-000001-01"
            bad_payload = {
                "symbol": symbol,
                "summary": "尝试交叉引用其他股票的公告证据。",
                "claims": [
                    {
                        "claim": "引用他股合同公告作为本股支持论据。",
                        "stance": "supporting",
                        "evidence_ids": [other_id],
                    }
                ],
                "conflicts": [],
                "missing_evidence": [],
                "assessment": "favorable",
                "confidence": 0.85,
                "confidence_kind": "uncalibrated_evidence",
            }
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(content=json.dumps(bad_payload, ensure_ascii=False))
                    )
                ]
            )

        # 正常综合路径：严格基于 ToolMessage 返回的事实生成结构化结论
        ind_env = next((env for name, env in tool_results if name == "get_stock_indicators"), {})
        ind_data = ind_env.get("data") if isinstance(ind_env.get("data"), dict) else {}
        det_env = next((env for name, env in tool_results if name == "get_evidence_detail"), {})
        det_data = det_env.get("data") if isinstance(det_env.get("data"), dict) else None

        if not ann_items or det_data is None or det_env.get("status") != "ok":
            payload = {
                "symbol": symbol,
                "summary": (
                    f"{symbol} 确定性技术指标已获取，但截点前无合法可见公告或原文读取受阻，"
                    "依据证据不足原则保持未知。"
                ),
                "claims": [],
                "conflicts": [],
                "missing_evidence": ["截点前未检索到有效公开公告，缺乏事件面直接证据。"],
                "assessment": "insufficient_evidence",
                "confidence": 0.15,
                "confidence_kind": "uncalibrated_evidence",
            }
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(content=json.dumps(payload, ensure_ascii=False))
                    )
                ]
            )

        ev_id = str(det_data["evidence_id"])
        title = str(det_data.get("title", ""))
        excerpt = str(det_data.get("excerpt", ""))
        full_text = str(det_data.get("full_text") or "")
        combined_text = f"{title} {excerpt} {full_text}"

        ma5 = ind_data.get("ma5")
        ma20 = ind_data.get("ma20")
        tech_bullish = (
            isinstance(ma5, (int, float)) and isinstance(ma20, (int, float)) and ma5 > ma20
        )
        has_negative = any(kw in combined_text for kw in NEGATIVE_KEYWORDS)

        if has_negative:
            conflicts = []
            if tech_bullish:
                conflicts.append(
                    f"技术面 MA5({ma5}) 高于 MA20({ma20}) 呈多头排列，"
                    f"但公告《{title}》披露经营/业绩风险。"
                )
            else:
                conflicts.append(f"公告《{title}》提示潜在经营或业绩下行风险。")
            payload = {
                "symbol": symbol,
                "summary": (
                    f"{symbol} 存在技术面与基本面公告风险信号冲突，需保持审慎并重点核查原文。"
                ),
                "claims": [
                    {
                        "claim": f"截点前公告显示风险信号：{excerpt}",
                        "stance": "conflict" if tech_bullish else "counter",
                        "evidence_ids": [ev_id],
                    }
                ],
                "conflicts": conflicts,
                "missing_evidence": [],
                "assessment": "cautious",
                "confidence": 0.65,
                "confidence_kind": "uncalibrated_evidence",
            }
        else:
            payload = {
                "symbol": symbol,
                "summary": f"{symbol} 技术指标与截点前公告《{title}》形成正向印证，证据链完整。",
                "claims": [
                    {
                        "claim": f"截点前公告提供正向经营支撑：{excerpt}",
                        "stance": "supporting",
                        "evidence_ids": [ev_id],
                    }
                ],
                "conflicts": [],
                "missing_evidence": [],
                "assessment": "favorable",
                "confidence": 0.78,
                "confidence_kind": "uncalibrated_evidence",
            }

        return ChatResult(
            generations=[
                ChatGeneration(message=AIMessage(content=json.dumps(payload, ensure_ascii=False)))
            ]
        )
