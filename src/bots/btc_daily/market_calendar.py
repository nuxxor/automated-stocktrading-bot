"""
US market calendar helpers (NYSE-style holidays and early closes).
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Set

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


def _observed_date(day: date) -> date:
    """Apply weekend observation rules."""
    if day.weekday() == 5:  # Saturday
        return day - timedelta(days=1)
    if day.weekday() == 6:  # Sunday
        return day + timedelta(days=1)
    return day


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Nth weekday of a month (weekday: Monday=0)."""
    first = date(year, month, 1)
    shift = (weekday - first.weekday() + 7) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """Last weekday of a month (weekday: Monday=0)."""
    next_month = date(year, month, 28) + timedelta(days=4)
    last_day = next_month - timedelta(days=next_month.day)
    shift = (last_day.weekday() - weekday + 7) % 7
    return last_day - timedelta(days=shift)


def _easter_date(year: int) -> date:
    """Anonymous Gregorian algorithm for Easter Sunday."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def nyse_holidays(year: int) -> Set[date]:
    """NYSE full holiday dates for a year."""
    holidays = set()

    holidays.add(_observed_date(date(year, 1, 1)))  # New Year's Day
    holidays.add(_nth_weekday(year, 1, 0, 3))       # MLK Day
    holidays.add(_nth_weekday(year, 2, 0, 3))       # Washington's Birthday
    holidays.add(_easter_date(year) - timedelta(days=2))  # Good Friday
    holidays.add(_last_weekday(year, 5, 0))         # Memorial Day
    holidays.add(_observed_date(date(year, 6, 19))) # Juneteenth
    holidays.add(_observed_date(date(year, 7, 4)))  # Independence Day
    holidays.add(_nth_weekday(year, 9, 0, 1))       # Labor Day
    holidays.add(_nth_weekday(year, 11, 3, 4))      # Thanksgiving
    holidays.add(_observed_date(date(year, 12, 25)))  # Christmas

    next_new_year = date(year + 1, 1, 1)
    if next_new_year.weekday() == 5:
        holidays.add(date(year, 12, 31))

    return holidays


def _previous_weekday(day: date) -> date:
    """Return the previous weekday (Mon-Fri)."""
    prev_day = day - timedelta(days=1)
    while prev_day.weekday() >= 5:
        prev_day -= timedelta(days=1)
    return prev_day


def nyse_early_closes(year: int, holidays: Set[date]) -> Set[date]:
    """NYSE early close dates for a year (treated as closed for this bot)."""
    early = set()

    thanksgiving = _nth_weekday(year, 11, 3, 4)
    early.add(thanksgiving + timedelta(days=1))  # Day after Thanksgiving

    july4_obs = _observed_date(date(year, 7, 4))
    early.add(_previous_weekday(july4_obs))

    christmas_obs = _observed_date(date(year, 12, 25))
    early.add(_previous_weekday(christmas_obs))

    early = {d for d in early if d.weekday() < 5 and d not in holidays}
    return early


def _default_market_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo("America/New_York")
        except Exception:
            pass
    return timezone(timedelta(hours=-5))


@dataclass
class USMarketCalendar:
    """Holiday/early close calendar for US markets."""
    tzinfo: timezone = field(default_factory=_default_market_tz)
    _holidays_by_year: Dict[int, Set[date]] = field(default_factory=dict)
    _early_by_year: Dict[int, Set[date]] = field(default_factory=dict)

    def get_market_date(self, now: datetime) -> date:
        """Convert a datetime to the market's local date."""
        return now.astimezone(self.tzinfo).date()

    def _ensure_year(self, year: int) -> None:
        if year not in self._holidays_by_year:
            holidays = nyse_holidays(year)
            self._holidays_by_year[year] = holidays
            self._early_by_year[year] = nyse_early_closes(year, holidays)

    def is_holiday(self, day: date) -> bool:
        self._ensure_year(day.year)
        return day in self._holidays_by_year[day.year]

    def is_early_close(self, day: date) -> bool:
        self._ensure_year(day.year)
        return day in self._early_by_year[day.year]
