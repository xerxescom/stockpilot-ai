"""验证规则筛选基线的确定性、同分排序、剔除原因与空名单输出。"""

from datetime import date
from pathlib import Path

from stockpilot.data.snapshots import load_snapshot
from stockpilot.services.market import compute_market_regime
from stockpilot.services.screener import ScreenerConfig, screen_candidates


def test_v0_snapshot_screener_reproducible_and_excludes_bad_stocks() -> None:
    snapshot = load_snapshot(Path("tests/fixtures/v0_snapshot"))
    as_of_date = date(2026, 8, 20)

    res1 = screen_candidates(snapshot, as_of_date=as_of_date)
    res2 = screen_candidates(snapshot, as_of_date=as_of_date)
    assert res1 == res2

    selected_symbols = [c.symbol for c in res1.selected]
    assert selected_symbols == ["600001", "600002", "000001"]

    excluded_map = {item.symbol: item for item in res1.excluded}
    assert "600004" in excluded_map
    assert "INSUFFICIENT_TRADED_BARS" in excluded_map["600004"].reason_codes
    assert "000005" in excluded_map
    assert "EXCESSIVE_VOLATILITY" in excluded_map["000005"].reason_codes
    assert "INSUFFICIENT_LIQUIDITY" in excluded_map["000005"].reason_codes

    regime = compute_market_regime(
        snapshot.index_bars,
        snapshot.bars_by_symbol,
        as_of_date=as_of_date,
        index_symbol=snapshot.manifest.index_symbol,
    )
    assert regime.regime == "bullish"
    assert regime.sample_stocks > 0


def test_screener_outputs_empty_list_when_all_rejected() -> None:
    snapshot = load_snapshot(Path("tests/fixtures/v0_snapshot"))
    strict_cfg = ScreenerConfig(min_score=99.9)
    res = screen_candidates(snapshot, as_of_date=date(2026, 8, 20), config=strict_cfg)
    assert res.selected == []
    assert res.empty_reason is not None
    assert len(res.excluded) == snapshot.manifest.symbols.__len__()
