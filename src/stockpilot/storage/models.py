"""账本表及跨 SQLite、PostgreSQL 的时间字段。"""

from datetime import UTC, date, datetime

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, String, Text
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    """账本模型共用的声明式基类。"""


class UTCDateTime(TypeDecorator[datetime]):
    """以 UTC 保存时间，补回 SQLite 读取时丢失的时区信息。"""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """保存前统一为 UTC，拒绝缺少时区的时间。"""
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("账本时间须包含时区")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """返回含时区的 UTC 时间，供研究截点比较。"""
        if value is None:
            return None
        if value.utcoffset() is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class DataSnapshotRow(Base):
    """目录位置及原始清单，方便核验每个历史版本。"""

    __tablename__ = "data_snapshots"

    snapshot_id: Mapped[str] = mapped_column(Text, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    as_of: Mapped[datetime] = mapped_column(UTCDateTime())
    snapshot_dir: Mapped[str] = mapped_column(Text)
    manifest_json: Mapped[dict] = mapped_column(JSON)


class DailyBarRow(Base):
    """股票和指数共用日线表，交易状态保留缺失与停牌的区别。"""

    __tablename__ = "daily_bars"

    snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("data_snapshots.snapshot_id"), primary_key=True
    )
    symbol: Mapped[str] = mapped_column(String(6), primary_key=True)
    trade_date: Mapped[date] = mapped_column(primary_key=True)
    exchange: Mapped[str] = mapped_column(String(5))
    status: Mapped[str] = mapped_column(String(10))
    open: Mapped[float | None]
    high: Mapped[float | None]
    low: Mapped[float | None]
    close: Mapped[float | None]
    volume: Mapped[int | None] = mapped_column(BigInteger)
    amount: Mapped[float | None]


class AnnouncementRow(Base):
    """按快照与证据 ID 保存原始公告记录，供之后审计。"""

    __tablename__ = "announcements"

    snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("data_snapshots.snapshot_id"), primary_key=True
    )
    evidence_id: Mapped[str] = mapped_column(Text, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(6))
    symbols: Mapped[list[str]] = mapped_column(JSON)
    title: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(UTCDateTime())
    first_observed_at: Mapped[datetime] = mapped_column(UTCDateTime())
    collection_mode: Mapped[str] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(64))
    excerpt: Mapped[str] = mapped_column(Text)
    full_text: Mapped[str | None] = mapped_column(Text)


class ResearchRunRow(Base):
    """以运行 ID 关联使用的快照、研究截点与策略版本。"""

    __tablename__ = "research_runs"

    run_id: Mapped[str] = mapped_column(Text, primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("data_snapshots.snapshot_id"), index=True)
    as_of: Mapped[datetime] = mapped_column(UTCDateTime())
    strategy_version: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=lambda: datetime.now(UTC))
