"""生成可分发的 V0 合成冻结快照，用于离线演示和回归测试。"""

import hashlib
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

from stockpilot.data.snapshots import save_snapshot
from stockpilot.schemas.market import (
    AnnouncementRecord,
    SnapshotBarRecord,
    SnapshotManifest,
)
from stockpilot.validation import BEIJING

# 样本区间采用上交所公布的休市安排，运行时只读取生成的日期列表。
_CLOSED_DATES = {
    date(2026, 4, 6),
    date(2026, 5, 1),
    date(2026, 5, 4),
    date(2026, 5, 5),
    date(2026, 6, 19),
}


def _fixture_trading_days(start: date, end: date) -> list[date]:
    """生成固定样本区间的合成交易日历。"""
    dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return [day for day in dates if day.weekday() < 5 and day not in _CLOSED_DATES]


def _announcement(
    *, excerpt: str, full_text: str | None = None, **fields: object
) -> AnnouncementRecord:
    """按 UTF-8 正文或摘录计算该合成版本的内容哈希。"""
    return AnnouncementRecord.model_validate(
        {
            **fields,
            "excerpt": excerpt,
            "full_text": full_text,
            "content_hash": hashlib.sha256((full_text or excerpt).encode("utf-8")).hexdigest(),
        }
    )


def _make_trend_bars(
    symbol: str,
    exchange: Literal["SSE", "SZSE", "INDEX"],
    trading_days: list[date],
    *,
    start_price: float,
    daily_drift: float,
    amplitude: float,
    base_amount: float,
    suspended_after_idx: int | None = None,
    oscillate_sign: bool = False,
) -> list[SnapshotBarRecord]:
    """构造可复现的趋势、波动或样本不足序列。"""
    bars: list[SnapshotBarRecord] = []
    price = start_price
    for idx, day in enumerate(trading_days):
        if (
            suspended_after_idx is not None
            and idx >= suspended_after_idx
            and day <= date(2026, 8, 20)
        ):
            bars.append(
                SnapshotBarRecord(
                    symbol=symbol,
                    exchange=exchange,
                    trade_date=day,
                    status="suspended" if day < date(2026, 7, 1) else "missing",
                )
            )
            continue

        wave = ((-1) ** idx) * amplitude if oscillate_sign else (((idx % 5) - 2) * amplitude * 0.25)
        step_ret = daily_drift + wave
        open_p = round(price * (1.0 + step_ret * 0.3), 2)
        close_p = round(max(1.0, price * (1.0 + step_ret)), 2)
        high_p = round(max(open_p, close_p) * (1.0 + amplitude * 0.6), 2)
        low_p = round(max(0.5, min(open_p, close_p) * (1.0 - amplitude * 0.5)), 2)
        volume = max(1000, int(base_amount / (close_p * 100.0)))
        amount = round(volume * 100.0 * close_p, 2)
        bars.append(
            SnapshotBarRecord(
                symbol=symbol,
                exchange=exchange,
                trade_date=day,
                status="traded",
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=volume,
                amount=amount,
            )
        )
        price = close_p
    return bars


def build_v0_snapshot(output_dir: Path) -> SnapshotManifest:
    """构建并保存 V0 演示用冻结快照。"""
    trading_days = _fixture_trading_days(date(2026, 4, 1), date(2026, 8, 28))
    as_of = datetime(2026, 8, 20, 20, 30, 0, tzinfo=BEIJING)

    index_bars = _make_trend_bars(
        "000300",
        "INDEX",
        trading_days,
        start_price=3400.0,
        daily_drift=0.0012,
        amplitude=0.006,
        base_amount=2.5e11,
    )

    bars_by_symbol: dict[str, list[SnapshotBarRecord]] = {
        # 3 只主力高分候选（流动性充沛、低波动、稳定上行）
        "600001": _make_trend_bars(
            "600001",
            "SSE",
            trading_days,
            start_price=12.0,
            daily_drift=0.0032,
            amplitude=0.008,
            base_amount=4.2e8,
        ),
        "600002": _make_trend_bars(
            "600002",
            "SSE",
            trading_days,
            start_price=20.0,
            daily_drift=0.0028,
            amplitude=0.009,
            base_amount=3.6e8,
        ),
        "000001": _make_trend_bars(
            "000001",
            "SZSE",
            trading_days,
            start_price=15.0,
            daily_drift=0.0024,
            amplitude=0.009,
            base_amount=3.1e8,
        ),
        # 仅缺失公告的合规股（排名第4，可用于单股测试 missing_evidence）
        "000002": _make_trend_bars(
            "000002",
            "SZSE",
            trading_days,
            start_price=18.0,
            daily_drift=0.0018,
            amplitude=0.010,
            base_amount=2.0e8,
        ),
        # 只有截点后公告的合规股（测试 PIT 防泄漏）
        "600003": _make_trend_bars(
            "600003",
            "SSE",
            trading_days,
            start_price=22.0,
            daily_drift=0.0016,
            amplitude=0.010,
            base_amount=1.8e8,
        ),
        # 含标的错配公告（测试错配拒绝）
        "000004": _make_trend_bars(
            "000004",
            "SZSE",
            trading_days,
            start_price=14.0,
            daily_drift=0.0014,
            amplitude=0.011,
            base_amount=1.5e8,
        ),
        # 长期停牌导致样本不足（确定性规则剔除）
        "600004": _make_trend_bars(
            "600004",
            "SSE",
            trading_days,
            start_price=10.0,
            daily_drift=0.0010,
            amplitude=0.010,
            base_amount=1.2e8,
            suspended_after_idx=15,
        ),
        # 高波动 + 低流动性（确定性规则剔除）
        "000005": _make_trend_bars(
            "000005",
            "SZSE",
            trading_days,
            start_price=8.0,
            daily_drift=-0.0010,
            amplitude=0.075,
            base_amount=1.5e7,
            oscillate_sign=True,
        ),
        # 下行弱势股（未达最低得分线）
        "600005": _make_trend_bars(
            "600005",
            "SSE",
            trading_days,
            start_price=25.0,
            daily_drift=-0.0025,
            amplitude=0.012,
            base_amount=1.6e8,
        ),
    }

    announcements = [
        _announcement(
            evidence_id="ev-600001-01",
            symbol="600001",
            symbols=["600001"],
            title="关于签订算力液冷设备重大日常经营合同的公告",
            source="synthetic-sse-disclosure",
            source_url="https://example.invalid/announcements/ev-600001-01",
            published_at=datetime(2026, 8, 18, 18, 10, 0, tzinfo=BEIJING),
            first_observed_at=datetime(2026, 8, 18, 18, 25, 0, tzinfo=BEIJING),
            collection_mode="forward_observed",
            excerpt="公司全资子公司近期签署液冷机柜供货框架合同，合同总金额约4.8亿元，占上年度营收21%。",
            full_text="合成公告正文：合同自2026年8月起分批交付，预计对2026年下半年经营业绩产生积极影响。",
        ),
        _announcement(
            evidence_id="ev-600001-02",
            symbol="600001",
            symbols=["600001"],
            title="2026年半年度主要经营数据自愿性披露公告",
            source="synthetic-sse-disclosure",
            source_url="https://example.invalid/announcements/ev-600001-02",
            published_at=datetime(2026, 8, 20, 19, 45, 0, tzinfo=BEIJING),
            first_observed_at=datetime(2026, 8, 20, 20, 30, 0, tzinfo=BEIJING),
            collection_mode="forward_observed",
            excerpt="2026年上半年实现营业收入28.4亿元，同比增长18.6%，经营活动现金流净额同比改善。",
        ),
        _announcement(
            evidence_id="ev-600002-01",
            symbol="600002",
            symbols=["600002"],
            title="2026年半年度业绩预减暨客户集中度风险提示公告",
            source="synthetic-sse-disclosure",
            source_url="https://example.invalid/announcements/ev-600002-01",
            published_at=datetime(2026, 8, 19, 17, 30, 0, tzinfo=BEIJING),
            first_observed_at=datetime(2026, 8, 19, 17, 50, 0, tzinfo=BEIJING),
            collection_mode="forward_observed",
            excerpt="预计2026年上半年归母净利润同比下降28%-35%，前两大客户采购排期延后且毛利率承压。",
            full_text="合成公告正文：虽然近期二级市场股价上涨，但基本面受核心客户降价及研发费用上升拖累，请投资者注意风险。",
        ),
        _announcement(
            evidence_id="ev-000001-01",
            symbol="000001",
            symbols=["000001"],
            title="关于部分募投项目结项并节余资金永久补充流动资金的公告",
            source="synthetic-szse-disclosure",
            source_url="https://example.invalid/announcements/ev-000001-01",
            published_at=datetime(2026, 8, 17, 19, 0, 0, tzinfo=BEIJING),
            first_observed_at=datetime(2026, 8, 17, 19, 15, 0, tzinfo=BEIJING),
            collection_mode="forward_observed",
            excerpt="智能制造升级项目已按期投产，节余募集资金6200万元永久补充流动资金，产能利用率稳步提升。",
        ),
        # PIT 泄漏陷阱1：发布时间在 as_of 之后
        _announcement(
            evidence_id="ev-600003-future-pub",
            symbol="600003",
            symbols=["600003"],
            title="重大资产重组停牌筹划公告（未来信息）",
            source="synthetic-sse-disclosure",
            source_url="https://example.invalid/announcements/ev-600003-future-pub",
            published_at=datetime(2026, 8, 21, 8, 30, 0, tzinfo=BEIJING),
            first_observed_at=datetime(2026, 8, 21, 8, 35, 0, tzinfo=BEIJING),
            collection_mode="forward_observed",
            excerpt=(
                "公司拟筹划重大资产重组事项，此条信息在 2026-08-20T20:30:00+08:00 截点时尚未发生。"
            ),
        ),
        # PIT 泄漏陷阱2：发布时间在截点前，但系统首次观察时间晚于截点（次日补采）
        _announcement(
            evidence_id="ev-600003-late-obs",
            symbol="600003",
            symbols=["600003"],
            title="子公司获得专项补贴公告（次日首次观察）",
            source="synthetic-sse-disclosure",
            source_url="https://example.invalid/announcements/ev-600003-late-obs",
            published_at=datetime(2026, 8, 20, 19, 0, 0, tzinfo=BEIJING),
            first_observed_at=datetime(2026, 8, 21, 9, 5, 0, tzinfo=BEIJING),
            collection_mode="historical_reconstruction",
            excerpt="该公告在次日补抓入库，截点 2026-08-20T20:30:00+08:00 不可见。",
        ),
        # 标的错配陷阱：symbol 与 symbols 不一致
        _announcement(
            evidence_id="ev-000004-mismatch",
            symbol="000004",
            symbols=["600005"],
            title="控股股东增持股份进展公告（标的错配样本）",
            source="synthetic-szse-disclosure",
            source_url="https://example.invalid/announcements/ev-000004-mismatch",
            published_at=datetime(2026, 8, 19, 18, 0, 0, tzinfo=BEIJING),
            first_observed_at=datetime(2026, 8, 19, 18, 10, 0, tzinfo=BEIJING),
            collection_mode="forward_observed",
            excerpt="控股股东累计增持600005股份120万股，该记录存在标的标签错配。",
        ),
    ]

    manifest = SnapshotManifest(
        snapshot_id="snap-v0-demo-20260820",
        created_at=datetime(2026, 8, 28, 18, 0, 0, tzinfo=BEIJING),
        as_of=as_of,
        universe_version="demo-mainboard-v0",
        transform_version="norm-v1",
        collection_mode="synthetic_fixture",
        symbols=list(bars_by_symbol.keys()),
        index_symbol="000300",
        date_start=trading_days[0],
        date_end=trading_days[-1],
        files=[],
        warnings=[
            "合成离线演示快照：仅用于工程契约、时间截点防泄漏与 Agent 评测验证，"
            "不代表真实市场行情。"
        ],
    )
    return save_snapshot(
        output_dir,
        manifest,
        bars_by_symbol=bars_by_symbol,
        index_bars=index_bars,
        announcements=announcements,
        calendar_dates=trading_days,
    )


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "tests/fixtures/v0_snapshot"
    written = build_v0_snapshot(target)
    print(f"Saved snapshot {written.snapshot_id} to {target} ({len(written.files)} files)")
