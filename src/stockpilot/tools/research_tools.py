"""4 个只读 LangChain 工具：底层直接复用 Phase 2/3 确定性函数，不直接访问网络或数据库。"""

from time import perf_counter
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from stockpilot.data.announcements import filter_visible_announcements
from stockpilot.schemas.evidence import ToolCallTrace, ToolEnvelope
from stockpilot.services.indicators import compute_stock_indicators, slice_traded_bars
from stockpilot.tools.context import ToolRuntimeContext
from stockpilot.validation import BEIJING


class _GetBarsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(description="6位A股股票代码，例如 600001")
    limit: int = Field(default=20, ge=1, le=120, description="返回最近N个交易日行情")


class _GetIndicatorsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(description="6位A股股票代码，例如 600001")


class _SearchAnnouncementsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(description="6位A股股票代码，例如 600001")
    limit: int = Field(default=5, ge=1, le=20, description="最多返回公告条数")


class _GetEvidenceDetailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_id: str = Field(min_length=1, description="公告证据唯一 ID，例如 ev-600001-01")


def build_research_tools(ctx: ToolRuntimeContext) -> list[StructuredTool]:
    """为单次受控运行绑定 4 个只读工具实例。"""
    as_of_date = ctx.as_of.astimezone(BEIJING).date()

    def _envelope(
        *,
        tool_name: str,
        status: str,
        source: str,
        data: dict[str, Any] | list[Any] | None = None,
        warnings: list[str] | None = None,
        error_code: str | None = None,
    ) -> ToolEnvelope:
        return ToolEnvelope(
            status=status,  # type: ignore[arg-type]
            tool_name=tool_name,
            data=data,
            source=source,
            snapshot_id=ctx.snapshot.manifest.snapshot_id,
            effective_as_of=ctx.as_of,
            warnings=warnings or [],
            error_code=error_code,
        )

    def _record_and_dump(
        tool_name: str,
        arguments: dict[str, Any],
        envelope: ToolEnvelope,
        start: float,
    ) -> str:
        elapsed = round((perf_counter() - start) * 1000, 2)
        ctx.call_log.append(
            ToolCallTrace(
                step=len(ctx.call_log) + 1,
                tool_name=tool_name,
                arguments=arguments,
                status=envelope.status,
                error_code=envelope.error_code,
                elapsed_ms=elapsed,
            )
        )
        return envelope.model_dump_json()

    def get_stock_bars(symbol: str, limit: int = 20) -> str:
        """读取指定股票在截点日及之前的日线行情（受上下文窗口上限约束）。"""
        start = perf_counter()
        args = {"symbol": symbol, "limit": limit}
        if symbol not in ctx.allowed_symbols:
            env = _envelope(
                tool_name="get_stock_bars",
                status="error",
                source="snapshot-bars",
                error_code="SYMBOL_NOT_ALLOWED",
                warnings=[f"标的 {symbol} 不在本次运行允许研究范围内"],
            )
            return _record_and_dump("get_stock_bars", args, env, start)

        bars = ctx.snapshot.bars_by_symbol.get(symbol)
        if bars is None:
            env = _envelope(
                tool_name="get_stock_bars",
                status="unavailable",
                source="snapshot-bars",
                error_code="SYMBOL_NOT_IN_SNAPSHOT",
            )
            return _record_and_dump("get_stock_bars", args, env, start)

        effective_limit = min(max(1, limit), ctx.max_bars_window)
        warnings: list[str] = []
        if limit > ctx.max_bars_window:
            warnings.append(f"请求窗口 {limit} 超过系统上限，已截断为 {ctx.max_bars_window}")

        traded, slice_warnings = slice_traded_bars(bars, as_of_date=as_of_date)
        warnings.extend(slice_warnings)
        sliced = traded[-effective_limit:]
        if not sliced:
            env = _envelope(
                tool_name="get_stock_bars",
                status="unavailable",
                source="snapshot-bars",
                warnings=warnings,
                error_code="NO_BARS_BEFORE_AS_OF",
            )
            return _record_and_dump("get_stock_bars", args, env, start)

        env = _envelope(
            tool_name="get_stock_bars",
            status="ok",
            source="snapshot-bars",
            warnings=warnings,
            data={
                "symbol": symbol,
                "row_count": len(sliced),
                "bars": [bar.model_dump(mode="json") for bar in sliced],
            },
        )
        return _record_and_dump("get_stock_bars", args, env, start)

    def get_stock_indicators(symbol: str) -> str:
        """获取指定股票在截点日的确定性技术指标（MA5/MA20/ATR14/波动率/收益）。"""
        start = perf_counter()
        args = {"symbol": symbol}
        if symbol not in ctx.allowed_symbols:
            env = _envelope(
                tool_name="get_stock_indicators",
                status="error",
                source="deterministic-indicators",
                error_code="SYMBOL_NOT_ALLOWED",
            )
            return _record_and_dump("get_stock_indicators", args, env, start)

        bars = ctx.snapshot.bars_by_symbol.get(symbol, [])
        result = compute_stock_indicators(symbol, bars, as_of_date=as_of_date)
        status = "ok" if result.status == "ok" else "partial"
        env = _envelope(
            tool_name="get_stock_indicators",
            status=status,
            source="deterministic-indicators",
            data=result.model_dump(mode="json"),
            warnings=result.warnings,
            error_code=None if result.status == "ok" else f"INDICATOR_{result.status.upper()}",
        )
        return _record_and_dump("get_stock_indicators", args, env, start)

    def search_announcements(symbol: str, limit: int = 5) -> str:
        """检索截点时间之前可见且属于指定股票的公告列表（不含未来或错配公告）。"""
        start = perf_counter()
        args = {"symbol": symbol, "limit": limit}
        if symbol not in ctx.allowed_symbols:
            env = _envelope(
                tool_name="search_announcements",
                status="error",
                source="snapshot-announcements",
                error_code="SYMBOL_NOT_ALLOWED",
            )
            return _record_and_dump("search_announcements", args, env, start)

        visible, rejected = filter_visible_announcements(
            ctx.snapshot.announcements,
            as_of=ctx.as_of,
            symbol=symbol,
        )
        # 倒序返回最近公告
        ordered = list(reversed(visible))[: max(1, min(limit, 20))]
        warnings: list[str] = []
        blocked_count = sum(1 for item, _ in rejected if item.symbol == symbol)
        if blocked_count > 0:
            warnings.append(f"已按截点与标的规则过滤 {blocked_count} 条不可见或错配公告")

        if not ordered:
            env = _envelope(
                tool_name="search_announcements",
                status="unavailable",
                source="snapshot-announcements",
                data={"symbol": symbol, "items": []},
                warnings=warnings,
                error_code="NO_VISIBLE_ANNOUNCEMENTS",
            )
            return _record_and_dump("search_announcements", args, env, start)

        env = _envelope(
            tool_name="search_announcements",
            status="ok",
            source="snapshot-announcements",
            warnings=warnings,
            data={
                "symbol": symbol,
                "count": len(ordered),
                "items": [
                    {
                        "evidence_id": item.evidence_id,
                        "title": item.title,
                        "source": item.source,
                        "published_at": item.published_at.isoformat(),
                        "first_observed_at": item.first_observed_at.isoformat(),
                        "excerpt": item.excerpt,
                    }
                    for item in ordered
                ],
            },
        )
        return _record_and_dump("search_announcements", args, env, start)

    def get_evidence_detail(evidence_id: str) -> str:
        """按 evidence_id 读取一条截点前合法公告的原文摘要与完整核验元数据。"""
        start = perf_counter()
        args = {"evidence_id": evidence_id}
        visible, _ = filter_visible_announcements(ctx.snapshot.announcements, as_of=ctx.as_of)
        match = next(
            (
                item
                for item in visible
                if item.evidence_id == evidence_id
                and item.symbol in ctx.allowed_symbols
                and item.symbol in item.symbols
            ),
            None,
        )
        if match is None:
            env = _envelope(
                tool_name="get_evidence_detail",
                status="unavailable",
                source="snapshot-announcements",
                error_code="EVIDENCE_NOT_FOUND_OR_AFTER_AS_OF",
                warnings=["指定 evidence_id 不存在、晚于研究截点或存在标的错配"],
            )
            return _record_and_dump("get_evidence_detail", args, env, start)

        env = _envelope(
            tool_name="get_evidence_detail",
            status="ok",
            source=match.source,
            data={
                "evidence_id": match.evidence_id,
                "symbol": match.symbol,
                "symbols": match.symbols,
                "title": match.title,
                "source": match.source,
                "source_url": str(match.source_url),
                "published_at": match.published_at.isoformat(),
                "first_observed_at": match.first_observed_at.isoformat(),
                "collection_mode": match.collection_mode,
                "content_hash": match.content_hash,
                "excerpt": match.excerpt,
                "full_text": match.full_text,
            },
        )
        return _record_and_dump("get_evidence_detail", args, env, start)

    return [
        StructuredTool.from_function(
            func=get_stock_bars,
            name="get_stock_bars",
            description="读取指定股票在截点日及之前的最近日线行情。",
            args_schema=_GetBarsInput,
        ),
        StructuredTool.from_function(
            func=get_stock_indicators,
            name="get_stock_indicators",
            description="读取指定股票已计算好的确定性技术指标（MA、ATR、波动率、收益率）。",
            args_schema=_GetIndicatorsInput,
        ),
        StructuredTool.from_function(
            func=search_announcements,
            name="search_announcements",
            description="检索截点前对指定股票合法可见的公告清单及 evidence_id。",
            args_schema=_SearchAnnouncementsInput,
        ),
        StructuredTool.from_function(
            func=get_evidence_detail,
            name="get_evidence_detail",
            description="按 evidence_id 读取单条公告的原文片段、发布/观察时间与来源哈希。",
            args_schema=_GetEvidenceDetailInput,
        ),
    ]
