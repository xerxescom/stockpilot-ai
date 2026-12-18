"""检查研究截点内可见且标的匹配的公告。"""

from datetime import datetime

from stockpilot.schemas.market import AnnouncementRecord


def filter_visible_announcements(
    records: list[AnnouncementRecord],
    *,
    as_of: datetime,
    symbol: str | None = None,
) -> tuple[list[AnnouncementRecord], list[tuple[AnnouncementRecord, str]]]:
    """按输入顺序返回可见记录及每条拒绝记录的首个审计原因代码。"""
    if as_of.utcoffset() is None:
        raise ValueError("研究截点须包含时区")

    visible = []
    rejected = []
    for record in records:
        if record.first_observed_at < record.published_at:
            rejected.append((record, "OBSERVED_BEFORE_PUBLICATION"))
        elif record.published_at > as_of:
            rejected.append((record, "PUBLISHED_AFTER_AS_OF"))
        elif record.first_observed_at > as_of:
            rejected.append((record, "OBSERVED_AFTER_AS_OF"))
        elif record.symbol not in record.symbols or (
            symbol is not None and record.symbol != symbol
        ):
            rejected.append((record, "SYMBOL_MISMATCH"))
        else:
            visible.append(record)
    return visible, rejected
