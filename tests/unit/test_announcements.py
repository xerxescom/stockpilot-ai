"""验证公告截点防泄漏与标的错配过滤。"""

import hashlib
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from stockpilot.data.announcements import filter_visible_announcements
from stockpilot.data.snapshots import load_snapshot
from stockpilot.schemas.market import AnnouncementRecord
from stockpilot.validation import BEIJING


def _ann(
    evidence_id: str,
    symbol: str,
    symbols: list[str],
    published_at: datetime,
    first_observed_at: datetime,
) -> AnnouncementRecord:
    return AnnouncementRecord(
        evidence_id=evidence_id,
        symbol=symbol,
        symbols=symbols,
        title=f"公告-{evidence_id}",
        source="synthetic",
        source_url=f"https://example.invalid/{evidence_id}",
        published_at=published_at,
        first_observed_at=first_observed_at,
        collection_mode="forward_observed",
        content_hash=hashlib.sha256(evidence_id.encode("utf-8")).hexdigest(),
        excerpt="测试摘录",
    )


def test_filter_rejects_future_and_mismatch() -> None:
    as_of = datetime(2026, 8, 20, 20, 30, 0, tzinfo=BEIJING)
    records = [
        _ann(
            "ev-ok-eq",
            "600001",
            ["600001"],
            datetime(2026, 8, 20, 19, 0, 0, tzinfo=BEIJING),
            datetime(2026, 8, 20, 20, 30, 0, tzinfo=BEIJING),
        ),
        _ann(
            "ev-future-pub",
            "600001",
            ["600001"],
            datetime(2026, 8, 21, 8, 0, 0, tzinfo=BEIJING),
            datetime(2026, 8, 21, 8, 5, 0, tzinfo=BEIJING),
        ),
        _ann(
            "ev-late-obs",
            "600001",
            ["600001"],
            datetime(2026, 8, 20, 18, 0, 0, tzinfo=BEIJING),
            datetime(2026, 8, 21, 9, 0, 0, tzinfo=BEIJING),
        ),
        _ann(
            "ev-mismatch",
            "600001",
            ["000001"],
            datetime(2026, 8, 19, 18, 0, 0, tzinfo=BEIJING),
            datetime(2026, 8, 19, 18, 10, 0, tzinfo=BEIJING),
        ),
    ]
    visible, rejected = filter_visible_announcements(records, as_of=as_of, symbol="600001")
    assert [item.evidence_id for item in visible] == ["ev-ok-eq"]
    assert [(item.evidence_id, reason) for item, reason in rejected] == [
        ("ev-future-pub", "PUBLISHED_AFTER_AS_OF"),
        ("ev-late-obs", "OBSERVED_AFTER_AS_OF"),
        ("ev-mismatch", "SYMBOL_MISMATCH"),
    ]


def test_v0_fixture_announcements_pit_isolation() -> None:
    snap = load_snapshot(Path("tests/fixtures/v0_snapshot"))
    visible, rejected = filter_visible_announcements(
        snap.announcements,
        as_of=snap.manifest.as_of,
    )
    visible_ids = {item.evidence_id for item in visible}
    assert "ev-600001-01" in visible_ids
    assert "ev-600001-02" in visible_ids
    assert "ev-600002-01" in visible_ids
    assert "ev-000001-01" in visible_ids
    rejected_ids = {item.evidence_id for item, _ in rejected}
    assert "ev-600003-future-pub" in rejected_ids
    assert "ev-600003-late-obs" in rejected_ids
    assert "ev-000004-mismatch" in rejected_ids
    assert not any(record.symbol == "000002" for record in snap.announcements)
    for record in snap.announcements:
        payload = (record.full_text or record.excerpt).encode("utf-8")
        assert record.content_hash == hashlib.sha256(payload).hexdigest()


def test_symbol_filter_rejects_both_sides_of_mismatch() -> None:
    """主标的与关联标的必须相符，不能从任一侧绕过校验。"""
    as_of = datetime(2026, 8, 20, 20, 30, tzinfo=BEIJING)
    record = _ann("mismatch", "000004", ["600005"], as_of, as_of)
    for symbol in ("000004", "600005"):
        assert filter_visible_announcements([record], as_of=as_of, symbol=symbol) == (
            [],
            [(record, "SYMBOL_MISMATCH")],
        )


def test_observation_before_publication_rejected_at_both_boundaries() -> None:
    """模型校验和研究过滤都检查时间顺序。"""
    published = datetime(2026, 8, 20, 20, 30, tzinfo=BEIJING)
    too_early = published.replace(hour=19)
    with pytest.raises(ValidationError, match="首次观察时间不得早于发布时间"):
        _ann("early", "600001", ["600001"], published, too_early)

    record = _ann("early", "600001", ["600001"], published, published)
    invalid = record.model_copy(update={"first_observed_at": too_early})
    assert filter_visible_announcements([invalid], as_of=published) == (
        [],
        [(invalid, "OBSERVED_BEFORE_PUBLICATION")],
    )
