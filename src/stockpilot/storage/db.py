"""建立数据库引擎，并在独立事务内写入快照和研究运行。"""

import os
from datetime import datetime
from itertools import chain
from pathlib import Path
from uuid import UUID

from sqlalchemy import Engine, create_engine, event, insert, make_url
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from stockpilot.data.snapshots import FrozenSnapshot, SnapshotIntegrityError
from stockpilot.storage.models import (
    AnnouncementRow,
    Base,
    DailyBarRow,
    DataSnapshotRow,
    ResearchRunRow,
)

_DEFAULT_DATABASE_URL = "sqlite:///data/stockpilot.db"
_INSERT_BY_DIALECT = {"sqlite": sqlite_insert, "postgresql": postgresql_insert}


def create_engine_and_init(database_url: str | None = None) -> Engine:
    """建立账本表并返回引擎，供调用方创建会话工厂。"""
    if database_url is None:
        database_url = os.environ.get("STOCKPILOT_DATABASE_URL", _DEFAULT_DATABASE_URL)
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
        if url.query.get("uri") != "true":
            Path(url.database).parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(url)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _connection_record) -> None:
            """每次 SQLite 连接都启用快照外键。"""
            cursor = connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys = ON")
            finally:
                cursor.close()

    Base.metadata.create_all(engine)
    return engine


def ingest_snapshot(
    session_factory: sessionmaker[Session], snapshot: FrozenSnapshot
) -> dict[str, int]:
    """整份快照在同一事务入库，返回各表本次新增的行数。"""
    manifest = snapshot.manifest
    snapshot_id = manifest.snapshot_id
    manifest_json = manifest.model_dump(mode="json")
    counts = {"snapshots": 0, "daily_bars": 0, "announcements": 0}

    with session_factory.begin() as session:
        # 先在数据库争取快照主键，避免两个写入者同时通过应用层的存在检查。
        insert_snapshot = _INSERT_BY_DIALECT[session.get_bind().dialect.name]
        statement = (
            insert_snapshot(DataSnapshotRow)
            .values(
                snapshot_id=snapshot_id,
                created_at=manifest.created_at,
                as_of=manifest.as_of,
                snapshot_dir=str(snapshot.snapshot_dir),
                manifest_json=manifest_json,
            )
            .on_conflict_do_nothing(index_elements=[DataSnapshotRow.snapshot_id])
            .returning(DataSnapshotRow.snapshot_id)
        )
        if session.scalar(statement) is None:
            existing = session.get_one(DataSnapshotRow, snapshot_id)
            if existing.manifest_json != manifest_json:
                raise SnapshotIntegrityError(f"账本已存在不同内容的快照：{snapshot_id}")
            return counts

        bars = [
            {"snapshot_id": snapshot_id, **bar.model_dump()}
            for bar in chain(
                snapshot.index_bars, chain.from_iterable(snapshot.bars_by_symbol.values())
            )
        ]
        announcements = [
            {
                "snapshot_id": snapshot_id,
                **record.model_dump(exclude={"source_url"}),
                "source_url": str(record.source_url),
            }
            for record in snapshot.announcements
        ]
        if bars:
            session.execute(insert(DailyBarRow), bars)
        if announcements:
            session.execute(insert(AnnouncementRow), announcements)
        counts.update(snapshots=1, daily_bars=len(bars), announcements=len(announcements))

    return counts


def record_research_run(
    session_factory: sessionmaker[Session],
    *,
    run_id: str | UUID,
    snapshot_id: str,
    as_of: datetime,
    strategy_version: str,
) -> str:
    """记录已选定的快照和策略版本，幂等写入并返回研究运行 ID。"""
    stored_id = str(run_id)
    with session_factory.begin() as session:
        insert_run = _INSERT_BY_DIALECT[session.get_bind().dialect.name]
        statement = (
            insert_run(ResearchRunRow)
            .values(
                run_id=stored_id,
                snapshot_id=snapshot_id,
                as_of=as_of,
                strategy_version=strategy_version,
            )
            .on_conflict_do_nothing(index_elements=[ResearchRunRow.run_id])
        )
        session.execute(statement)
    return stored_id
