"""验证 d1/d3/d5 观察收益标签计算与未成熟样本处理。"""

from datetime import date
from pathlib import Path

from stockpilot.data.calendar import TradingCalendar
from stockpilot.data.snapshots import load_snapshot
from stockpilot.evaluation.labels import compute_observation_labels
from stockpilot.evaluation.metrics import summarize_baseline
from stockpilot.services.screener import ScreenerConfig, screen_candidates


def test_observation_labels_matured_and_immature() -> None:
    snapshot = load_snapshot(Path("tests/fixtures/v0_snapshot"))
    calendar = TradingCalendar.from_dates(snapshot.calendar_dates)

    # 2026-08-20 在快照中后续还有 6 个交易日，d1/d3/d5 均已成熟
    lbl_matured = compute_observation_labels(
        snapshot,
        "600001",
        trade_date=date(2026, 8, 20),
        calendar=calendar,
    )
    assert lbl_matured.d1_status == "matured"
    assert lbl_matured.d3_status == "matured"
    assert lbl_matured.d5_status == "matured"
    assert lbl_matured.d5_return is not None

    # 2026-08-27 在快照末尾只有 1 个后续交易日，d3/d5 未成熟必须保持 None
    lbl_immature = compute_observation_labels(
        snapshot,
        "600001",
        trade_date=date(2026, 8, 27),
        calendar=calendar,
    )
    assert lbl_immature.d1_status == "matured"
    assert lbl_immature.d3_status == "immature"
    assert lbl_immature.d3_return is None
    assert lbl_immature.d5_status == "immature"
    assert lbl_immature.d5_return is None


def test_summarize_baseline_handles_normal_and_empty_watchlist() -> None:
    snapshot = load_snapshot(Path("tests/fixtures/v0_snapshot"))
    calendar = TradingCalendar.from_dates(snapshot.calendar_dates)

    res = screen_candidates(snapshot, as_of_date=date(2026, 8, 20))
    labels = {
        c.symbol: compute_observation_labels(
            snapshot,
            c.symbol,
            trade_date=date(2026, 8, 20),
            calendar=calendar,
        )
        for c in res.selected
    }
    summary = summarize_baseline(res, labels)
    assert summary["selected_count"] == 3
    assert summary["d5"]["matured_count"] == 3  # type: ignore[index]

    empty_res = screen_candidates(
        snapshot,
        as_of_date=date(2026, 8, 20),
        config=ScreenerConfig(min_score=99.9),
    )
    empty_summary = summarize_baseline(empty_res, {})
    assert empty_summary["selected_count"] == 0
    assert empty_summary["d1"]["mean_return"] is None  # type: ignore[index]
