"""验证交易日历覆盖区间检查与偏移边界。"""

from datetime import date

import pytest

from stockpilot.data.calendar import CalendarCoverageError, TradingCalendar


def test_calendar_queries_and_offsets() -> None:
    cal = TradingCalendar.from_dates(
        [
            date(2026, 8, 17),
            date(2026, 8, 18),
            date(2026, 8, 19),
            date(2026, 8, 20),
            date(2026, 8, 21),
        ]
    )
    assert cal.is_covered(date(2026, 8, 18))
    assert cal.is_trading_day(date(2026, 8, 18))
    assert cal.next_trading_day(date(2026, 8, 18)) == date(2026, 8, 19)
    assert cal.offset_trading_day(date(2026, 8, 18), 3) == date(2026, 8, 21)
    assert cal.offset_trading_day(date(2026, 8, 20), 3) is None
    assert cal.trading_days_between(date(2026, 8, 18), date(2026, 8, 20)) == [
        date(2026, 8, 18),
        date(2026, 8, 19),
        date(2026, 8, 20),
    ]


def test_calendar_out_of_coverage_raises() -> None:
    cal = TradingCalendar.from_dates([date(2026, 8, 19), date(2026, 8, 20)])
    assert not cal.is_covered(date(2026, 8, 21))
    with pytest.raises(CalendarCoverageError):
        cal.is_trading_day(date(2026, 8, 21))
    with pytest.raises(CalendarCoverageError):
        cal.next_trading_day(date(2026, 8, 20))
    with pytest.raises(CalendarCoverageError):
        cal.offset_trading_day(date(2026, 8, 21), 1)
    with pytest.raises(CalendarCoverageError):
        cal.trading_days_between(date(2026, 8, 19), date(2026, 8, 21))


def test_closed_date_offsets_use_only_listed_trading_days() -> None:
    """样本休市日落在覆盖区间内，偏移直接找到下一笔已知开市日。"""
    previous_day = date(2026, 4, 3)
    closed_day = date(2026, 4, 6)
    next_day = date(2026, 4, 7)
    cal = TradingCalendar.from_dates([next_day, previous_day, next_day])
    assert cal.is_covered(closed_day)
    assert not cal.is_trading_day(closed_day)
    assert cal.next_trading_day(closed_day) == next_day
    assert cal.offset_trading_day(closed_day, -1) == previous_day
    assert cal.offset_trading_day(closed_day, 0) is None
    assert cal.offset_trading_day(previous_day, 0) == previous_day
    assert cal.offset_trading_day(previous_day, -1) is None
    assert cal.trading_days_between(previous_day, next_day) == [previous_day, next_day]
