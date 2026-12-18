"""仅依据已保存的交易日期进行日历查询。"""

from bisect import bisect_left, bisect_right
from datetime import date
from typing import Self


class CalendarCoverageError(Exception):
    """查询日期超出已知日历，或没有足够数据给出下一交易日。"""


class TradingCalendar:
    """以首末交易日之间的自然日作为查询覆盖区间。"""

    def __init__(self, dates: list[date]) -> None:
        """排序并去重，保留调用方提供的交易日期。"""
        if not dates:
            raise CalendarCoverageError("交易日历至少需要一个已知交易日")
        self._dates = tuple(sorted(set(dates)))

    @classmethod
    def from_dates(cls, dates: list[date]) -> Self:
        """用一份已知交易日列表构建日历。"""
        return cls(dates)

    def is_covered(self, d: date) -> bool:
        """判断日期是否位于首末交易日之间，包含两端。"""
        return self._dates[0] <= d <= self._dates[-1]

    def _require_coverage(self, d: date) -> None:
        """阻止把未知日期误当作休市。"""
        if not self.is_covered(d):
            raise CalendarCoverageError(f"{d} 超出交易日历覆盖区间")

    def is_trading_day(self, d: date) -> bool:
        """区间内查是否开市，区间外报告覆盖错误。"""
        return self.offset_trading_day(d, 0) is not None

    def next_trading_day(self, d: date) -> date:
        """返回严格晚于基准日期的首个交易日。"""
        result = self.offset_trading_day(d, 1)
        if result is None:
            raise CalendarCoverageError(f"{d} 之后没有已知交易日")
        return result

    def offset_trading_day(self, d: date, offset: int) -> date | None:
        """从基准日向前或向后数交易日。零偏移仅返回交易日自身。"""
        self._require_coverage(d)
        left = bisect_left(self._dates, d)
        if offset == 0:
            return d if self._dates[left] == d else None
        if offset > 0:
            target = bisect_right(self._dates, d) + offset - 1
        else:
            target = left + offset
        return self._dates[target] if 0 <= target < len(self._dates) else None

    def trading_days_between(self, start: date, end: date) -> list[date]:
        """返回闭区间内的交易日，两个端点都须在覆盖范围内。"""
        self._require_coverage(start)
        self._require_coverage(end)
        return list(self._dates[bisect_left(self._dates, start) : bisect_right(self._dates, end)])
