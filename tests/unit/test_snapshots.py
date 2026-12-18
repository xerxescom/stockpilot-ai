"""验证冻结快照读写、哈希校验与篡改拒绝。"""

import hashlib
import json
import runpy
from datetime import date, datetime
from pathlib import Path
from statistics import mean, pstdev

import pytest
from pydantic import ValidationError

from stockpilot.data.snapshots import (
    SnapshotIntegrityError,
    load_snapshot,
    save_snapshot,
    verify_snapshot_integrity,
)
from stockpilot.schemas.market import (
    AnnouncementRecord,
    SnapshotBarRecord,
    SnapshotManifest,
)
from stockpilot.validation import BEIJING


def _sample_manifest() -> SnapshotManifest:
    return SnapshotManifest(
        snapshot_id="snap-test-001",
        created_at=datetime(2026, 8, 20, 21, 0, 0, tzinfo=BEIJING),
        as_of=datetime(2026, 8, 20, 20, 30, 0, tzinfo=BEIJING),
        universe_version="test-v1",
        transform_version="norm-v1",
        collection_mode="synthetic_fixture",
        symbols=["600001"],
        index_symbol="000300",
        date_start=date(2026, 8, 19),
        date_end=date(2026, 8, 20),
        files=[],
    )


def _write_test_snapshot(target: Path) -> None:
    bars = {
        "600001": [
            SnapshotBarRecord(
                symbol="600001",
                exchange="SSE",
                trade_date=date(2026, 8, 19),
                status="traded",
                open=10.0,
                high=10.5,
                low=9.8,
                close=10.2,
                volume=1000,
                amount=1020000.0,
            ),
            SnapshotBarRecord(
                symbol="600001",
                exchange="SSE",
                trade_date=date(2026, 8, 20),
                status="suspended",
            ),
        ]
    }
    index_bars = [
        SnapshotBarRecord(
            symbol="000300",
            exchange="INDEX",
            trade_date=date(2026, 8, 19),
            status="traded",
            open=3400.0,
            high=3420.0,
            low=3390.0,
            close=3410.0,
            volume=100000,
            amount=100000000.0,
        )
    ]
    announcements = [
        AnnouncementRecord(
            evidence_id="ev-1",
            symbol="600001",
            symbols=["600001"],
            title="测试公告",
            source="synthetic-fixture",
            source_url="https://example.invalid/ev-1",
            published_at=datetime(2026, 8, 20, 19, 0, 0, tzinfo=BEIJING),
            first_observed_at=datetime(2026, 8, 20, 19, 5, 0, tzinfo=BEIJING),
            collection_mode="forward_observed",
            content_hash=hashlib.sha256(b"demo").hexdigest(),
            excerpt="合成公告摘要",
        )
    ]
    save_snapshot(
        target,
        _sample_manifest(),
        bars_by_symbol=bars,
        index_bars=index_bars,
        announcements=announcements,
        calendar_dates=[date(2026, 8, 19), date(2026, 8, 20)],
    )


def test_snapshot_roundtrip_and_integrity(tmp_path: Path) -> None:
    snap_dir = tmp_path / "snap"
    _write_test_snapshot(snap_dir)

    manifest = verify_snapshot_integrity(snap_dir)
    assert manifest.snapshot_id == "snap-test-001"
    loaded = load_snapshot(snap_dir)
    assert loaded.bars_by_symbol["600001"][1].status == "suspended"
    assert loaded.bars_by_symbol["600001"][1].close is None
    assert loaded.announcements[0].evidence_id == "ev-1"


def test_snapshot_tamper_rejected(tmp_path: Path) -> None:
    snap_dir = tmp_path / "snap"
    _write_test_snapshot(snap_dir)

    bars_file = snap_dir / "bars.json"
    bars_file.write_text(bars_file.read_text("utf-8").replace("10.2", "99.9"), encoding="utf-8")

    with pytest.raises(SnapshotIntegrityError, match="SHA-256 与清单不符"):
        load_snapshot(snap_dir)


def test_snapshot_missing_file_rejected(tmp_path: Path) -> None:
    snap_dir = tmp_path / "snap"
    _write_test_snapshot(snap_dir)
    (snap_dir / "calendar.json").unlink()

    with pytest.raises(SnapshotIntegrityError, match="无法读取"):
        load_snapshot(snap_dir)


def test_v0_fixture_snapshot_loads_cleanly() -> None:
    fixture_dir = Path("tests/fixtures/v0_snapshot")
    snapshot = load_snapshot(fixture_dir)
    assert snapshot.manifest.snapshot_id == "snap-v0-demo-20260820"
    assert len(snapshot.bars_by_symbol) == 9
    cutoff = date(2026, 8, 20)
    assert snapshot.manifest.as_of == datetime(2026, 8, 20, 20, 30, tzinfo=BEIJING)
    assert snapshot.calendar_dates[0] == date(2026, 4, 1)
    assert snapshot.calendar_dates[-1] == date(2026, 8, 28)
    assert len(snapshot.calendar_dates) == 103
    after_cutoff = [d for d in snapshot.calendar_dates if d > cutoff]
    assert len(after_cutoff) == 6
    assert after_cutoff[::2] == [date(2026, 8, day) for day in (21, 25, 27)]
    assert all(row.exchange == "INDEX" for row in snapshot.index_bars)
    for symbol in (*snapshot.bars_by_symbol, "000300"):
        assert snapshot.bars_through(symbol, after_cutoff[-1])[-1].trade_date == cutoff

    thin_sample = snapshot.bars_through("600004", cutoff)
    assert {row.status for row in thin_sample} == {"traded", "missing", "suspended"}
    assert sum(row.status == "traded" for row in thin_sample) < 25


def test_fixture_market_profiles() -> None:
    """用简单统计确认合成趋势和流动性场景可区分。"""
    snapshot = load_snapshot(Path("tests/fixtures/v0_snapshot"))
    cutoff = snapshot.manifest.as_of.date()
    for symbol in ("600001", "600002", "000001", "000002", "600003"):
        rows = snapshot.bars_through(symbol, cutoff)
        closes = [row.close for row in rows if row.close is not None]
        assert mean(closes[-5:]) > mean(closes[-20:]) > mean(closes[-60:])
        assert mean(row.amount for row in rows[-20:] if row.amount is not None) > 1e8

    rows = snapshot.bars_through("000005", cutoff)[-20:]
    closes = [row.close for row in rows if row.close is not None]
    returns = [curr / prev - 1 for prev, curr in zip(closes, closes[1:], strict=False)]
    assert pstdev(returns) > 0.05
    assert mean(row.amount for row in rows if row.amount is not None) < 2e7


def test_v0_fixture_generator_reproduces_bytes(tmp_path: Path) -> None:
    """用相同数据重建样本，比较全部文件字节。"""
    build = runpy.run_path("scripts/build_v0_snapshot.py")["build_v0_snapshot"]
    manifest = build(tmp_path)
    fixture_dir = Path("tests/fixtures/v0_snapshot")
    for name in ("manifest.json", *(entry.path for entry in manifest.files)):
        assert (tmp_path / name).read_bytes() == (fixture_dir / name).read_bytes()


@pytest.mark.parametrize(
    ("kind", "error"),
    [
        ("unsorted", None),
        ("duplicate", "重复交易日期"),
        ("invalid_json", "数据格式无效"),
        ("record_count", "记录数与清单不符"),
        ("missing_entry", "缺少必需文件"),
    ],
)
def test_load_checks_structure_after_hash_matches(tmp_path: Path, kind: str, error: str) -> None:
    """哈希与清单更新后，仍须检查数据结构、行数和日期。"""
    _write_test_snapshot(tmp_path)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    bars_path = tmp_path / "bars.json"
    bars = json.loads(bars_path.read_bytes())
    entry = next(entry for entry in manifest["files"] if entry["path"] == "bars.json")
    if kind == "missing_entry":
        manifest["files"].remove(entry)
    elif kind == "record_count":
        entry["record_count"] += 1
    else:
        bars["600001"].reverse()
        if kind == "duplicate":
            bars["600001"][1] = bars["600001"][0]
        payload = b"{" if kind == "invalid_json" else json.dumps(bars).encode("utf-8")
        bars_path.write_bytes(payload)
        entry["sha256"] = hashlib.sha256(payload).hexdigest()
    manifest_path.write_bytes(json.dumps(manifest).encode("utf-8"))

    if error is None:
        dates = [row.trade_date for row in load_snapshot(tmp_path).bars_by_symbol["600001"]]
        assert dates == [date(2026, 8, 19), date(2026, 8, 20)]
    else:
        with pytest.raises(SnapshotIntegrityError, match=error):
            verify_snapshot_integrity(tmp_path)


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "traded", "amount": None},
        {"status": "traded", "open": 11.0},
        {"status": "suspended", "volume": 0},
        {"status": "missing", "amount": 0.0},
        {"status": "unknown", "volume": 0},
    ],
)
def test_bar_rejects_inconsistent_prices_or_status(overrides: dict) -> None:
    """缺失状态保留空值，真实交易状态要求完整且合理的行情。"""
    data = {"symbol": "600001", "exchange": "SSE", "trade_date": date(2026, 8, 20)}
    if overrides["status"] == "traded":
        data.update(open=10, high=10.5, low=9.8, close=10.2, volume=100, amount=102000)
    with pytest.raises(ValidationError):
        SnapshotBarRecord.model_validate(data | overrides)
