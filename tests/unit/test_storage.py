"""验证 SQLAlchemy 最小账本的幂等写入、冲突检测与多版本共存。"""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from stockpilot.data.snapshots import SnapshotIntegrityError, load_snapshot
from stockpilot.storage.db import create_engine_and_init, ingest_snapshot, record_research_run
from stockpilot.storage.models import DailyBarRow, DataSnapshotRow, ResearchRunRow
from stockpilot.validation import BEIJING


def test_ingest_snapshot_idempotent_and_versioned(tmp_path: Path) -> None:
    db_path = tmp_path / "ledger.db"
    engine = create_engine_and_init(f"sqlite:///{db_path.as_posix()}")
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        snapshot = load_snapshot(Path("tests/fixtures/v0_snapshot"))
        first = ingest_snapshot(session_factory, snapshot)
        assert first["snapshots"] == 1
        assert first["daily_bars"] > 0
        assert first["announcements"] > 0

        # 重复入库同快照，全部幂等跳过。
        second = ingest_snapshot(session_factory, snapshot)
        assert second == {"snapshots": 0, "daily_bars": 0, "announcements": 0}

        # 同 snapshot_id 但内容不同时拒绝覆盖。
        tampered = replace(
            snapshot,
            manifest=snapshot.manifest.model_copy(update={"universe_version": "tampered"}),
        )
        with pytest.raises(SnapshotIntegrityError):
            ingest_snapshot(session_factory, tampered)

        # 新版本快照共存，不覆盖旧版本。
        v2_manifest = snapshot.manifest.model_copy(update={"snapshot_id": "snap-v0-demo-v2"})
        v2_snapshot = replace(snapshot, manifest=v2_manifest)
        third = ingest_snapshot(session_factory, v2_snapshot)
        assert third["snapshots"] == 1

        with session_factory() as session:
            snap_count = session.scalar(select(func.count()).select_from(DataSnapshotRow))
            bar_count = session.scalar(select(func.count()).select_from(DailyBarRow))
            assert snap_count == 2
            assert bar_count == first["daily_bars"] * 2

        stored_id = record_research_run(
            session_factory,
            run_id="run-001",
            snapshot_id=snapshot.manifest.snapshot_id,
            as_of=datetime(2026, 8, 20, 20, 30, 0, tzinfo=BEIJING),
            strategy_version="rule-v1",
        )
        assert stored_id == "run-001"
        # 同一 run_id 重复写入应幂等跳过，不触发主键冲突。
        dup_id = record_research_run(
            session_factory,
            run_id="run-001",
            snapshot_id=snapshot.manifest.snapshot_id,
            as_of=datetime(2026, 8, 20, 20, 30, 0, tzinfo=BEIJING),
            strategy_version="rule-v1",
        )
        assert dup_id == "run-001"
        with session_factory() as session:
            assert session.scalar(select(func.count()).select_from(ResearchRunRow)) == 1
    finally:
        engine.dispose()
