"""验证确定性技术指标的数值精度、边界处理与防前视切片。"""

from datetime import date, timedelta

import pytest

from stockpilot.schemas.market import SnapshotBarRecord
from stockpilot.services.indicators import (
    compute_atr,
    compute_ma,
    compute_stock_indicators,
    compute_volatility,
)


def _bars_from_closes(
    closes: list[float],
    *,
    start: date = date(2026, 7, 1),
    symbol: str = "600001",
    spread: float = 0.5,
) -> list[SnapshotBarRecord]:
    bars: list[SnapshotBarRecord] = []
    for i, c in enumerate(closes):
        day = start + timedelta(days=i)
        bars.append(
            SnapshotBarRecord(
                symbol=symbol,
                exchange="SSE",
                trade_date=day,
                status="traded",
                open=c,
                high=round(c + spread, 4),
                low=round(max(0.01, c - spread), 4),
                close=c,
                volume=10000,
                amount=round(c * 10000 * 100.0, 2),
            )
        )
    return bars


def test_hand_calculated_ma_atr_and_volatility() -> None:
    closes = [10.0 + i * 0.5 for i in range(25)]
    bars = _bars_from_closes(closes, spread=0.5)
    as_of = bars[-1].trade_date

    # 手工核对 MA5 与 MA20
    expected_ma5 = sum(closes[-5:]) / 5
    expected_ma20 = sum(closes[-20:]) / 20
    assert compute_ma(closes, 5) == pytest.approx(expected_ma5, rel=1e-6)
    assert compute_ma(closes, 20) == pytest.approx(expected_ma20, rel=1e-6)

    # 每根 K 线高=close+0.5, 低=close-0.5, 前收=close-0.5 => TR = max(1.0, 1.0, 0.0) = 1.0
    assert compute_atr(bars, 14) == pytest.approx(1.0, rel=1e-6)

    ind = compute_stock_indicators("600001", bars, as_of_date=as_of)
    assert ind.status == "ok"
    assert ind.sample_size == 25
    assert ind.ma5 == pytest.approx(expected_ma5, rel=1e-4)
    assert ind.ma20 == pytest.approx(expected_ma20, rel=1e-4)
    assert ind.atr14 == pytest.approx(1.0, rel=1e-4)
    assert ind.volatility20 is not None and ind.volatility20 > 0


def test_constant_series_has_zero_volatility_and_zero_atr() -> None:
    bars = _bars_from_closes([10.0] * 25, spread=0.0)
    ind = compute_stock_indicators("600001", bars, as_of_date=bars[-1].trade_date)
    assert ind.status == "ok"
    assert ind.volatility20 == 0.0
    assert ind.atr14 == 0.0
    assert compute_volatility([10.0] * 25, 20) == 0.0


def test_insufficient_warmup_returns_none_not_zero() -> None:
    bars = _bars_from_closes([10.0 + i for i in range(10)])
    ind = compute_stock_indicators("600001", bars, as_of_date=bars[-1].trade_date)
    assert ind.status == "insufficient_data"
    assert ind.ma20 is None
    assert ind.atr14 is None
    assert ind.volatility20 is None


def test_future_bars_and_suspended_days_do_not_leak() -> None:
    closes = [10.0 + i * 0.2 for i in range(25)]
    bars = _bars_from_closes(closes)
    cutoff = bars[-1].trade_date

    # 插入一根停牌日（在截点前）和一根未来暴涨日（在截点后）
    bars.insert(
        10,
        SnapshotBarRecord(
            symbol="600001",
            exchange="SSE",
            trade_date=date(2026, 6, 15),
            status="suspended",
        ),
    )
    bars.append(
        SnapshotBarRecord(
            symbol="600001",
            exchange="SSE",
            trade_date=cutoff + timedelta(days=1),
            status="traded",
            open=999.0,
            high=999.0,
            low=999.0,
            close=999.0,
            volume=1000,
            amount=99900000.0,
        )
    )
    ind = compute_stock_indicators("600001", bars, as_of_date=cutoff)
    assert ind.status == "ok"
    assert ind.latest_trade_date == cutoff
    assert ind.latest_close == closes[-1]
    assert any("非交易日" in w for w in ind.warnings)
