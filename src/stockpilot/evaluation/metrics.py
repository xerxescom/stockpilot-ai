"""规则基线汇总指标：明确分母与成熟样本数，k=0 时返回 None 而非伪造 0%。"""

from stockpilot.evaluation.labels import ObservationLabel
from stockpilot.services.screener import ScreenerResult


def summarize_baseline(
    screener_result: ScreenerResult,
    labels_by_symbol: dict[str, ObservationLabel],
) -> dict[str, object]:
    """汇总确定性筛选基线的入选数量及各窗口观察表现。"""
    selected_symbols = [item.symbol for item in screener_result.selected]
    k = len(selected_symbols)

    def _window_stats(field_ret: str, field_status: str) -> dict[str, object]:
        matured_values: list[float] = []
        for sym in selected_symbols:
            lbl = labels_by_symbol.get(sym)
            if lbl is None:
                continue
            if getattr(lbl, field_status) == "matured":
                val = getattr(lbl, field_ret)
                if val is not None:
                    matured_values.append(float(val))
        matured_count = len(matured_values)
        if k == 0 or matured_count == 0:
            return {
                "selected_count": k,
                "matured_count": matured_count,
                "mean_return": None,
                "win_rate": None,
            }
        wins = sum(1 for v in matured_values if v > 0)
        return {
            "selected_count": k,
            "matured_count": matured_count,
            "mean_return": round(sum(matured_values) / matured_count, 6),
            "win_rate": round(wins / matured_count, 4),
        }

    return {
        "strategy_version": screener_result.strategy_version,
        "snapshot_id": screener_result.snapshot_id,
        "as_of_date": screener_result.as_of_date.isoformat(),
        "selected_count": k,
        "selected_symbols": selected_symbols,
        "excluded_count": len(screener_result.excluded),
        "d1": _window_stats("d1_return", "d1_status"),
        "d3": _window_stats("d3_return", "d3_status"),
        "d5": _window_stats("d5_return", "d5_status"),
    }
