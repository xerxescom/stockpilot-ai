"""确定性规则筛选与固定权重评分基线。"""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from stockpilot.data.snapshots import FrozenSnapshot
from stockpilot.services.indicators import IndicatorResult, compute_stock_indicators


class ScreenerConfig(BaseModel):
    """规则筛选器配置，带版本控制以便回溯与对照。"""

    model_config = ConfigDict(extra="forbid")

    strategy_version: str = "rule-v1"
    min_traded_bars: int = Field(default=25, ge=21)
    max_volatility_20d: float = Field(default=0.06, gt=0)
    min_avg_amount: float = Field(default=5e7, ge=0)
    max_candidates: int = Field(default=3, ge=1, le=5)
    min_score: float = Field(default=50.0, ge=0.0, le=100.0)


class ScreenedCandidate(BaseModel):
    """通过规则筛查并入选的候选股票。"""

    model_config = ConfigDict(extra="forbid")

    rank: int = Field(ge=1)
    symbol: str
    score: float
    indicators: IndicatorResult
    rationale: list[str]


class ExcludedStock(BaseModel):
    """被规则基线淘汰或暂不入选的股票及其确定性原因码。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str
    score: float | None = None
    reason_codes: list[str]
    details: str


class ScreenerResult(BaseModel):
    """规则基线完整输出：入选候选、淘汰原因与空名单说明。"""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    as_of_date: date
    strategy_version: str
    total_universe: int
    selected: list[ScreenedCandidate]
    excluded: list[ExcludedStock]
    empty_reason: str | None = None


def _score_indicator(ind: IndicatorResult) -> tuple[float, list[str]]:
    """根据已算出的确定性指标打分（0–100 分），固定公式无模型介入。"""
    assert ind.ma5 is not None
    assert ind.ma20 is not None
    assert ind.return_20d is not None
    assert ind.return_5d is not None
    assert ind.volatility20 is not None
    assert ind.avg_amount_20d is not None

    score = 40.0
    rationale: list[str] = []

    if ind.ma5 > ind.ma20:
        score += 18.0
        rationale.append("MA5 高于 MA20，短中期均线多头")
    if ind.latest_close is not None and ind.latest_close > ind.ma20:
        score += 7.0
        rationale.append("最新收盘价站稳 MA20 上方")

    # 20 日动量贡献：[-5%, +15%] 线性映射到 [-5, +20]
    mom_pts = max(-5.0, min(20.0, ind.return_20d * 133.3))
    score += mom_pts
    rationale.append(f"近20日收益 {ind.return_20d:.2%}")

    # 低波动加分：波动率越低分越高（上限 10 分）
    vol_pts = max(0.0, min(10.0, (0.04 - ind.volatility20) * 300.0))
    score += vol_pts

    # 流动性加分：平均成交额 >= 2 亿加 5 分
    if ind.avg_amount_20d >= 2e8:
        score += 5.0
        rationale.append("20日均成交额充足（>= 2亿元）")

    return round(max(0.0, min(100.0, score)), 2), rationale


def screen_candidates(
    snapshot: FrozenSnapshot,
    *,
    as_of_date: date,
    config: ScreenerConfig | None = None,
) -> ScreenerResult:
    """对快照内股票池执行确定性规则筛选与排名。"""
    cfg = config or ScreenerConfig()
    passed_pool: list[tuple[float, str, IndicatorResult, list[str]]] = []
    excluded: list[ExcludedStock] = []

    for symbol in sorted(snapshot.bars_by_symbol):
        bars = snapshot.bars_by_symbol[symbol]
        ind = compute_stock_indicators(symbol, bars, as_of_date=as_of_date, min_warmup=21)
        reasons: list[str] = []

        if ind.status != "ok":
            reasons.append(f"INDICATOR_{ind.status.upper()}")
        if ind.sample_size < cfg.min_traded_bars:
            reasons.append("INSUFFICIENT_TRADED_BARS")
        if ind.volatility20 is not None and ind.volatility20 > cfg.max_volatility_20d:
            reasons.append("EXCESSIVE_VOLATILITY")
        if ind.avg_amount_20d is not None and ind.avg_amount_20d < cfg.min_avg_amount:
            reasons.append("INSUFFICIENT_LIQUIDITY")

        if reasons:
            excluded.append(
                ExcludedStock(
                    symbol=symbol,
                    score=None,
                    reason_codes=reasons,
                    details=f"未通过基础门槛检查：{', '.join(reasons)}",
                )
            )
            continue

        score, rationale = _score_indicator(ind)
        if score < cfg.min_score:
            excluded.append(
                ExcludedStock(
                    symbol=symbol,
                    score=score,
                    reason_codes=["BELOW_MIN_SCORE"],
                    details=f"规则得分 {score:.2f} 低于最低阈值 {cfg.min_score:.2f}",
                )
            )
            continue

        passed_pool.append((score, symbol, ind, rationale))

    # 稳定同分排序：得分降序，同分按股票代码升序。
    passed_pool.sort(key=lambda item: (-item[0], item[1]))

    selected: list[ScreenedCandidate] = []
    for idx, (score, symbol, ind, rationale) in enumerate(passed_pool):
        if idx < cfg.max_candidates:
            selected.append(
                ScreenedCandidate(
                    rank=idx + 1,
                    symbol=symbol,
                    score=score,
                    indicators=ind,
                    rationale=rationale,
                )
            )
        else:
            excluded.append(
                ExcludedStock(
                    symbol=symbol,
                    score=score,
                    reason_codes=["EXCEEDED_TOP_K_LIMIT"],
                    details=(
                        f"规则得分 {score:.2f} 达标，但仅保留前 {cfg.max_candidates} 名"
                        f"（排名第 {idx + 1}）"
                    ),
                )
            )

    empty_reason = None
    if not selected:
        empty_reason = "全部标的均未满足确定性规则筛选条件，按宁缺毋滥原则输出空名单。"

    return ScreenerResult(
        snapshot_id=snapshot.manifest.snapshot_id,
        as_of_date=as_of_date,
        strategy_version=cfg.strategy_version,
        total_universe=len(snapshot.bars_by_symbol),
        selected=selected,
        excluded=excluded,
        empty_reason=empty_reason,
    )
