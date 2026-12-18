"""基础市场背景统计：基于指数日线与截点前股票池宽度，纯代码计算。"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from stockpilot.schemas.market import SnapshotBarRecord
from stockpilot.services.indicators import (
    compute_ma,
    compute_period_return,
    compute_volatility,
    slice_traded_bars,
)


class MarketRegimeSummary(BaseModel):
    """市场背景汇总结构。"""

    model_config = ConfigDict(extra="forbid")

    index_symbol: str
    as_of_date: date
    regime: Literal["bullish", "neutral", "bearish", "unavailable"]
    index_latest_close: float | None = None
    index_return_20d: float | None = None
    index_volatility_20d: float | None = None
    advancing_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    sample_stocks: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


def compute_market_regime(
    index_bars: list[SnapshotBarRecord],
    bars_by_symbol: dict[str, list[SnapshotBarRecord]],
    *,
    as_of_date: date,
    index_symbol: str = "000300",
) -> MarketRegimeSummary:
    """计算截点当日市场状态与上涨宽度。"""
    traded_idx, warnings = slice_traded_bars(index_bars, as_of_date=as_of_date)
    closes = [bar.close for bar in traded_idx if bar.close is not None]
    if len(closes) < 21:
        return MarketRegimeSummary(
            index_symbol=index_symbol,
            as_of_date=as_of_date,
            regime="unavailable",
            sample_stocks=0,
            warnings=[*warnings, f"指数有效样本 {len(closes)} 天，不足 21 天"],
        )

    ret20 = compute_period_return(closes, 20)
    vol20 = compute_volatility(closes, 20)
    ma5 = compute_ma(closes, 5)
    ma20 = compute_ma(closes, 20)

    advancing = 0
    total_valid = 0
    for bars in bars_by_symbol.values():
        traded_stock, _ = slice_traded_bars(bars, as_of_date=as_of_date)
        if len(traded_stock) < 2:
            continue
        prev_c = traded_stock[-2].close
        last_c = traded_stock[-1].close
        if prev_c is not None and last_c is not None and prev_c > 0:
            total_valid += 1
            if last_c > prev_c:
                advancing += 1

    adv_ratio = round(advancing / total_valid, 4) if total_valid > 0 else None
    if ret20 is None or ma5 is None or ma20 is None:
        regime: Literal["bullish", "neutral", "bearish", "unavailable"] = "unavailable"
    elif ret20 > 0.02 and ma5 >= ma20:
        regime = "bullish"
    elif ret20 < -0.02 and ma5 < ma20:
        regime = "bearish"
    else:
        regime = "neutral"

    return MarketRegimeSummary(
        index_symbol=index_symbol,
        as_of_date=as_of_date,
        regime=regime,
        index_latest_close=closes[-1],
        index_return_20d=ret20,
        index_volatility_20d=vol20,
        advancing_ratio=adv_ratio,
        sample_stocks=total_valid,
        warnings=warnings,
    )
