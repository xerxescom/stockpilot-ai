"""事后观察收益标签计算（d1 / d3 / d5）：未成熟标签保持 None，严禁伪造为 0。"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from stockpilot.data.calendar import CalendarCoverageError, TradingCalendar
from stockpilot.data.snapshots import FrozenSnapshot

HorizonStatus = Literal["matured", "immature", "missing_price"]


class ObservationLabel(BaseModel):
    """单只股票在基准交易日 T 之后第 1、3、5 个交易日的观察表现。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str
    trade_date: date
    base_close: float | None
    d1_date: date | None = None
    d1_return: float | None = None
    d1_status: HorizonStatus = "immature"
    d3_date: date | None = None
    d3_return: float | None = None
    d3_status: HorizonStatus = "immature"
    d5_date: date | None = None
    d5_return: float | None = None
    d5_status: HorizonStatus = "immature"
    return_basis: str = "close_to_close_observation_only"


def compute_observation_labels(
    snapshot: FrozenSnapshot,
    symbol: str,
    *,
    trade_date: date,
    calendar: TradingCalendar,
) -> ObservationLabel:
    """计算给定标的在 trade_date 收盘后的 d1 / d3 / d5 观察收益。

    注意：本函数仅用于离线规则基线复盘，严禁将返回结果注入截点 <= trade_date 的研究输入。
    """
    bars = snapshot.bars_by_symbol.get(symbol, [])
    price_by_date = {
        bar.trade_date: bar.close
        for bar in bars
        if bar.status == "traded" and bar.close is not None and bar.close > 0
    }
    base_close = price_by_date.get(trade_date)
    if base_close is None:
        return ObservationLabel(
            symbol=symbol,
            trade_date=trade_date,
            base_close=None,
            d1_status="missing_price",
            d3_status="missing_price",
            d5_status="missing_price",
        )

    def _horizon(offset: int) -> tuple[date | None, float | None, HorizonStatus]:
        try:
            target_day = calendar.offset_trading_day(trade_date, offset)
        except CalendarCoverageError:
            return None, None, "immature"
        if target_day is None:
            return None, None, "immature"
        target_close = price_by_date.get(target_day)
        if target_close is None:
            return target_day, None, "missing_price"
        ret = round((target_close - base_close) / base_close, 6)
        return target_day, ret, "matured"

    d1_date, d1_ret, d1_st = _horizon(1)
    d3_date, d3_ret, d3_st = _horizon(3)
    d5_date, d5_ret, d5_st = _horizon(5)
    return ObservationLabel(
        symbol=symbol,
        trade_date=trade_date,
        base_close=base_close,
        d1_date=d1_date,
        d1_return=d1_ret,
        d1_status=d1_st,
        d3_date=d3_date,
        d3_return=d3_ret,
        d3_status=d3_st,
        d5_date=d5_date,
        d5_return=d5_ret,
        d5_status=d5_st,
    )
