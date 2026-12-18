"""确定性技术指标纯函数：MA、ATR、波动率与区间收益。

严格遵守防前视纪律：
- 仅使用 trade_date <= as_of_date 且 status == "traded" 的交易日线；
- 样本不足时返回 None 与 insufficient_data，绝不把 NaN 填成 0，也绝不向后回填。
"""

import math
from datetime import date
from statistics import stdev
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from stockpilot.schemas.market import SnapshotBarRecord


class IndicatorResult(BaseModel):
    """单只标的在特定截止日期的确定性指标快照。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str
    as_of_date: date
    status: Literal["ok", "insufficient_data", "invalid_data"]
    sample_size: int = Field(ge=0)
    latest_trade_date: date | None = None
    latest_close: float | None = None
    ma5: float | None = None
    ma20: float | None = None
    atr14: float | None = None
    volatility20: float | None = None
    return_5d: float | None = None
    return_20d: float | None = None
    avg_amount_20d: float | None = None
    warnings: list[str] = Field(default_factory=list)
    calc_version: str = "ind-v1"


def slice_traded_bars(
    bars: list[SnapshotBarRecord],
    *,
    as_of_date: date,
) -> tuple[list[SnapshotBarRecord], list[str]]:
    """过滤出截点日及之前且实际成交（status == 'traded'）的日线，按日期升序。"""
    warnings: list[str] = []
    eligible = [bar for bar in bars if bar.trade_date <= as_of_date]
    non_traded = sum(1 for bar in eligible if bar.status != "traded")
    if non_traded > 0:
        warnings.append(f"跳过 {non_traded} 个非交易日（停牌/缺失/未知），未做零值或前值填充")
    traded = [bar for bar in eligible if bar.status == "traded"]
    traded.sort(key=lambda bar: bar.trade_date)
    return traded, warnings


def compute_ma(closes: list[float], window: int) -> float | None:
    """简单移动平均；样本不足 window 时返回 None。"""
    if window <= 0 or len(closes) < window:
        return None
    return round(sum(closes[-window:]) / window, 4)


def compute_atr(bars: list[SnapshotBarRecord], window: int = 14) -> float | None:
    """简单均值口径 ATR（真实波幅 TR = max(H-L, |H-prev_C|, |L-prev_C|)）。

    至少需要 window + 1 根连续成交日线以取得首日前收；不足则返回 None。
    """
    if window <= 0 or len(bars) < window + 1:
        return None
    trs: list[float] = []
    for idx in range(1, len(bars)):
        cur = bars[idx]
        prev = bars[idx - 1]
        if (
            cur.high is None
            or cur.low is None
            or prev.close is None
            or cur.high <= 0
            or cur.low <= 0
            or prev.close <= 0
        ):
            return None
        tr = max(
            cur.high - cur.low,
            abs(cur.high - prev.close),
            abs(cur.low - prev.close),
        )
        trs.append(tr)
    if len(trs) < window:
        return None
    return round(sum(trs[-window:]) / window, 4)


def compute_volatility(closes: list[float], window: int = 20) -> float | None:
    """近 window 个交易日简单日收益率的样本标准差（未年化）；样本不足返回 None。"""
    if window < 2 or len(closes) < window + 1:
        return None
    window_closes = closes[-(window + 1) :]
    returns: list[float] = []
    for idx in range(1, len(window_closes)):
        prev_c = window_closes[idx - 1]
        cur_c = window_closes[idx]
        if prev_c <= 0 or cur_c <= 0:
            return None
        returns.append((cur_c - prev_c) / prev_c)
    if len(returns) < 2:
        return None
    val = stdev(returns)
    if not math.isfinite(val):
        return None
    return round(val, 6)


def compute_period_return(closes: list[float], periods: int) -> float | None:
    """计算近 periods 个交易日区间收益率；至少需要 periods + 1 个收盘价。"""
    if periods <= 0 or len(closes) < periods + 1:
        return None
    base = closes[-(periods + 1)]
    latest = closes[-1]
    if base <= 0 or latest <= 0:
        return None
    return round((latest - base) / base, 6)


def compute_stock_indicators(
    symbol: str,
    bars: list[SnapshotBarRecord],
    *,
    as_of_date: date,
    min_warmup: int = 21,
) -> IndicatorResult:
    """计算单只股票在 as_of_date 的全部基础确定性指标。"""
    traded, warnings = slice_traded_bars(bars, as_of_date=as_of_date)
    sample_size = len(traded)
    if sample_size == 0:
        return IndicatorResult(
            symbol=symbol,
            as_of_date=as_of_date,
            status="insufficient_data",
            sample_size=0,
            warnings=[*warnings, "截止日期前无有效成交记录"],
        )

    closes: list[float] = []
    amounts: list[float] = []
    for bar in traded:
        if (
            bar.close is None
            or bar.open is None
            or bar.high is None
            or bar.low is None
            or bar.amount is None
            or bar.close <= 0
            or not math.isfinite(bar.close)
        ):
            return IndicatorResult(
                symbol=symbol,
                as_of_date=as_of_date,
                status="invalid_data",
                sample_size=sample_size,
                warnings=[*warnings, f"{bar.trade_date.isoformat()} 存在非法价格或缺失数值"],
            )
        closes.append(bar.close)
        amounts.append(bar.amount)

    latest_bar = traded[-1]
    ma5 = compute_ma(closes, 5)
    ma20 = compute_ma(closes, 20)
    atr14 = compute_atr(traded, 14)
    vol20 = compute_volatility(closes, 20)
    ret5 = compute_period_return(closes, 5)
    ret20 = compute_period_return(closes, 20)
    avg_amt_20 = round(sum(amounts[-20:]) / 20, 2) if len(amounts) >= 20 else None

    if sample_size < min_warmup or any(
        val is None for val in (ma5, ma20, atr14, vol20, ret5, ret20, avg_amt_20)
    ):
        warnings.append(f"有效成交样本 {sample_size} 天，低于完整预热要求 {min_warmup} 天")
        status: Literal["ok", "insufficient_data", "invalid_data"] = "insufficient_data"
    else:
        status = "ok"

    return IndicatorResult(
        symbol=symbol,
        as_of_date=as_of_date,
        status=status,
        sample_size=sample_size,
        latest_trade_date=latest_bar.trade_date,
        latest_close=latest_bar.close,
        ma5=ma5,
        ma20=ma20,
        atr14=atr14,
        volatility20=vol20,
        return_5d=ret5,
        return_20d=ret20,
        avg_amount_20d=avg_amt_20,
        warnings=warnings,
    )
