"""读写离线快照，并校验清单与实际文件的一致性。"""

import json
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from stockpilot.schemas.market import (
    AnnouncementRecord,
    SnapshotBarRecord,
    SnapshotFileEntry,
    SnapshotManifest,
)
from stockpilot.validation import BEIJING

_BARS = TypeAdapter(dict[str, list[SnapshotBarRecord]])
_INDEX_BARS = TypeAdapter(list[SnapshotBarRecord])
_ANNOUNCEMENTS = TypeAdapter(list[AnnouncementRecord])
_CALENDAR = TypeAdapter(list[date])
_REQUIRED_FILES = {"bars.json", "index_bars.json", "announcements.json", "calendar.json"}
_MANIFEST_NAME = "manifest.json"


class SnapshotIntegrityError(Exception):
    """快照文件缺失、内容损坏或清单不一致。"""


@dataclass(frozen=True)
class FrozenSnapshot:
    """已通过完整性校验的快照，保留存储目录以便追溯。"""

    manifest: SnapshotManifest
    bars_by_symbol: dict[str, list[SnapshotBarRecord]]
    index_bars: list[SnapshotBarRecord]
    announcements: list[AnnouncementRecord]
    calendar_dates: list[date]
    snapshot_dir: Path

    def bars_through(self, symbol: str, trade_date: date) -> list[SnapshotBarRecord]:
        """按已完成的研究交易日切片，最多读取清单截点所属交易日。"""
        cutoff = min(trade_date, self.manifest.as_of.astimezone(BEIJING).date())
        rows = (
            self.index_bars if symbol == self.manifest.index_symbol else self.bars_by_symbol[symbol]
        )
        return [row for row in rows if row.trade_date <= cutoff]


def _ordered_bars(symbol: str, records: list[SnapshotBarRecord]) -> list[SnapshotBarRecord]:
    """验证分组标的和交易日期唯一性，返回按日期排序的新列表。"""
    if any(record.symbol != symbol for record in records):
        raise SnapshotIntegrityError(f"{symbol} 的日线分组包含其他标的")
    if len({record.trade_date for record in records}) != len(records):
        raise SnapshotIntegrityError(f"{symbol} 的日线包含重复交易日期")
    return sorted(records, key=lambda record: record.trade_date)


def _json_bytes(value: object) -> bytes:
    """固定键顺序、UTF-8 编码和换行，供不同系统逐字节重建。"""
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")


def save_snapshot(
    snapshot_dir: Path,
    manifest: SnapshotManifest,
    *,
    bars_by_symbol: dict[str, list[SnapshotBarRecord]],
    index_bars: list[SnapshotBarRecord],
    announcements: list[AnnouncementRecord],
    calendar_dates: list[date],
) -> SnapshotManifest:
    """写入四份数据文件及其哈希，最后写清单并返回更新后的清单。"""
    data = {
        "bars.json": (
            _BARS.dump_python(
                {symbol: _ordered_bars(symbol, rows) for symbol, rows in bars_by_symbol.items()},
                mode="json",
            ),
            sum(map(len, bars_by_symbol.values())),
        ),
        "index_bars.json": (
            _INDEX_BARS.dump_python(_ordered_bars(manifest.index_symbol, index_bars), mode="json"),
            len(index_bars),
        ),
        "announcements.json": (
            _ANNOUNCEMENTS.dump_python(announcements, mode="json"),
            len(announcements),
        ),
        "calendar.json": (
            _CALENDAR.dump_python(sorted(calendar_dates), mode="json"),
            len(calendar_dates),
        ),
    }
    files = {}
    entries = []
    for name, (records, count) in data.items():
        payload = _json_bytes(records)
        files[name] = payload
        entries.append(
            SnapshotFileEntry(path=name, sha256=sha256(payload).hexdigest(), record_count=count)
        )
    saved_manifest = manifest.model_copy(update={"files": entries})
    files[_MANIFEST_NAME] = _json_bytes(saved_manifest.model_dump(mode="json"))
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in files.items():
        _snapshot_path(snapshot_dir, name).write_bytes(payload)
    return saved_manifest


def _snapshot_path(snapshot_dir: Path, name: str) -> Path:
    """将清单路径限制在快照目录内，含文件链接的实际目的地。"""
    relative = Path(name)
    path = snapshot_dir / relative
    if (
        relative.anchor
        or ".." in relative.parts
        or not path.resolve().is_relative_to(snapshot_dir.resolve())
    ):
        raise SnapshotIntegrityError(f"文件路径超出快照目录：{name}")
    return path


def _read_manifest_files(
    snapshot_dir: Path,
) -> tuple[SnapshotManifest, dict[str, bytes], dict[str, int]]:
    """读取文件一次，保留用于校验和解析的同一份字节。"""
    try:
        manifest = SnapshotManifest.model_validate_json(
            _snapshot_path(snapshot_dir, _MANIFEST_NAME).read_bytes()
        )
    except (OSError, ValidationError, ValueError) as exc:
        raise SnapshotIntegrityError("无法读取或解析 manifest.json") from exc

    counts = {entry.path: entry.record_count for entry in manifest.files}
    if len(counts) != len(manifest.files) or _MANIFEST_NAME in counts:
        raise SnapshotIntegrityError("清单含有重复文件或自引用")
    if missing := _REQUIRED_FILES.difference(counts):
        raise SnapshotIntegrityError(f"清单缺少必需文件：{', '.join(sorted(missing))}")

    files = {}
    for entry in manifest.files:
        try:
            payload = _snapshot_path(snapshot_dir, entry.path).read_bytes()
        except (OSError, ValueError) as exc:
            raise SnapshotIntegrityError(f"无法读取 {entry.path}") from exc
        if sha256(payload).hexdigest() != entry.sha256:
            raise SnapshotIntegrityError(f"{entry.path} 的 SHA-256 与清单不符")
        files[entry.path] = payload
    return manifest, files, counts


def load_snapshot(snapshot_dir: Path) -> FrozenSnapshot:
    """校验清单、数据格式、哈希与记录数，按日期返回各标的日线。"""
    manifest, files, counts = _read_manifest_files(snapshot_dir)
    try:
        bars_by_symbol = _BARS.validate_json(files["bars.json"])
        index_bars = _INDEX_BARS.validate_json(files["index_bars.json"])
        announcements = _ANNOUNCEMENTS.validate_json(files["announcements.json"])
        calendar_dates = _CALENDAR.validate_json(files["calendar.json"])
    except ValidationError as exc:
        raise SnapshotIntegrityError(f"快照数据格式无效：{exc.title}") from exc

    actual_counts = {
        "bars.json": sum(map(len, bars_by_symbol.values())),
        "index_bars.json": len(index_bars),
        "announcements.json": len(announcements),
        "calendar.json": len(calendar_dates),
    }
    for name, count in actual_counts.items():
        if count != counts[name]:
            raise SnapshotIntegrityError(f"{name} 的记录数与清单不符")

    return FrozenSnapshot(
        manifest=manifest,
        bars_by_symbol={
            symbol: _ordered_bars(symbol, rows) for symbol, rows in bars_by_symbol.items()
        },
        index_bars=_ordered_bars(manifest.index_symbol, index_bars),
        announcements=announcements,
        calendar_dates=sorted(calendar_dates),
        snapshot_dir=snapshot_dir,
    )


def verify_snapshot_integrity(snapshot_dir: Path) -> SnapshotManifest:
    """复用读取校验并返回清单，便于调用方记录已校验的版本。"""
    return load_snapshot(snapshot_dir).manifest
