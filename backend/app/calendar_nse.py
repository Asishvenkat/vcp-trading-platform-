"""Cash market sessions in India.

Offline regular-session calendar for the fixture period. Recheck the NSE equity
holiday circular and any ad hoc notices before extending to a new year. Short
special sessions are separate from the ordinary 09:15–15:30 schedule.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
OPEN = time(9, 15)
CLOSE = time(15, 30)

# NSE cash segment, trading holidays (not clearing holidays).
# https://www.nseindia.com/resources/exchange-communication-holidays
_CLOSURES = {
    2023: "0126 0307 0330 0404 0407 0414 0501 0629 0815 0919 1002 1024 1114 1127 1225",
    2024: "0122 0126 0308 0325 0329 0411 0417 0501 0520 0617 0717 0815 1002 1101 1115 1120 1225",
    2025: "0226 0314 0331 0410 0414 0418 0501 0815 0827 1002 1021 1022 1105 1225",
    2026: "0115 0126 0303 0326 0331 0403 0414 0501 0528 0626 0914 1002 1020 1110 1124 1225",
}
HOLIDAYS = frozenset(
    date(year, int(day[:2]), int(day[2:]))
    for year, dates in _CLOSURES.items()
    for day in dates.split()
)
_REGULAR = ((OPEN, CLOSE),)
_SPECIAL = {
    date(2023, 11, 12): ((time(18, 15), time(19, 15)),),
    date(2024, 1, 20): _REGULAR,
    date(2024, 3, 2): ((OPEN, time(10)), (time(11, 30), time(12, 30))),
    date(2024, 5, 18): ((OPEN, time(10)), (time(11, 30), time(12, 30))),
    date(2024, 11, 1): ((time(18), time(19)),),
    date(2025, 2, 1): _REGULAR,
    date(2025, 10, 21): ((time(13, 45), time(14, 45)),),
    date(2026, 2, 1): _REGULAR,
}


def sessions(day: date) -> tuple[tuple[time, time], ...]:
    """Known sessions, using ordinary weekdays outside the listed years."""
    if day in _SPECIAL:
        return _SPECIAL[day]
    return () if day.weekday() >= 5 or day in HOLIDAYS else _REGULAR


def is_session(day: date) -> bool:
    return bool(sessions(day))


def is_open(instant: datetime) -> bool:
    """Naive datetimes denote IST, aware datetimes are converted to IST."""
    value = instant.astimezone(IST) if instant.tzinfo else instant
    return any(start <= value.time() < end for start, end in sessions(value.date()))


def trading_days(start: date, end: date) -> list[date]:
    dates = (start + timedelta(days=n) for n in range((end - start).days + 1))
    return [day for day in dates if is_session(day)]


def bar_times(day: date, minutes: int = 5) -> list[datetime]:
    """Expected candle opening instants in exchange time."""
    if minutes < 1:
        raise ValueError("Candle interval must be positive")
    result = []
    for start, stop in sessions(day):
        current = datetime.combine(day, start, tzinfo=IST)
        while current < datetime.combine(day, stop, tzinfo=IST):
            result.append(current)
            current += timedelta(minutes=minutes)
    return result
