"""Point-in-time daily windows and genuine five-minute FYERS market bars.

FYERS history contains no historical order book. A 10 basis point spread
assumption is carried separately from its unmodified OHLCV observations.
Times on intraday bars mark the completed interval in exchange-local time.
"""

from collections import defaultdict, deque
from datetime import date, datetime, timedelta

from .brokers import BrokerError, FyersBroker
from .calendar_nse import IST, sessions, trading_days
from .ingest import ticker
from .market import Bar

SPREAD_PCT = 0.10
WARMUP = 452  # Longest configurable 200 DMA slope comparison.
VOLUME_SESSIONS = 20
Tapes = dict[str, dict[str, list[Bar]]]


def _window(start: str, end: str, today: date) -> tuple[date, date]:
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        raise BrokerError("Use YYYY-MM-DD dates for FYERS history") from None
    if (
        first.isoformat() != start
        or last.isoformat() != end
        or first.year < 1900
        or not first <= last <= today
        or (last - first).days >= 90
    ):
        raise BrokerError("Choose 1–90 calendar days ending no later than today")
    return first, last


def _history(
    broker: FyersBroker, symbol: str, first: date, last: date, *, daily: bool
) -> list[Bar]:
    """Respect adapter query limits. REST retries and grant-scoped caching live in the broker."""
    bars = {}
    while first <= last:
        until = min(first + timedelta(days=1094 if daily else 59), last)
        start, end = first.isoformat(), until.isoformat()
        page = broker.history(symbol, start, end, "D" if daily else "5")
        for row in page:
            stamp = row["time"]
            if row.get("simulated") or row.get("source", "fyers") != "fyers":
                raise BrokerError("Expected FYERS market data")
            if start <= stamp[:10] <= end:
                bars[stamp] = {**row, "source": "fyers", "spread": SPREAD_PCT}
        first = until + timedelta(days=1)
    return [bars[key] for key in sorted(bars)]


def _volume(bar: Bar, samples: list[int]) -> None:
    total = sum(samples)
    bar["rvol"] = round(bar["volume"] * len(samples) / total, 4) if total else 0.0
    bar["rvol_samples"] = len(samples)


def _sessions(
    candles: list[Bar], daily: list[Bar], days: list[date]
) -> dict[str, list[Bar]]:
    """Same-clock volume uses only earlier sessions, never later prints."""
    by_day = defaultdict(list)
    for bar in candles:
        by_day[bar["time"][:10]].append(bar)
    opening = {bar["time"]: bar["open"] for bar in daily}
    previous: deque[dict[str, int]] = deque(maxlen=VOLUME_SESSIONS)
    for day in days:
        key = day.isoformat()
        observations = {}
        tape = by_day.get(key, [])
        if tape:
            start = datetime.combine(day, sessions(day)[0][0]) + timedelta(minutes=5)
            # A late first print is not the opening price. A zero blocks
            # gap-sensitive entries if the real session open is unavailable.
            day_open = opening.get(key, 0.0)
            if tape[0]["time"] == start.isoformat(timespec="minutes"):
                day_open = tape[0]["open"]
            for bar in tape:
                clock = bar["time"][11:16]
                bar["session_open"] = day_open
                _volume(bar, [row[clock] for row in previous if clock in row])
                observations[clock] = bar["volume"]
        # Missing sessions count toward the lookback, without inserting prices.
        previous.append(observations)
    return dict(by_day)


def load(
    broker: FyersBroker, symbols: list[str], start: str, end: str
) -> tuple[dict[str, list[Bar]], Tapes]:
    """Fetch scanner warm-up plus 20 previous sessions of relative-volume data.

    The current session may have no completed candles yet. Its streamed prices
    can use the preceding daily scan and prior intraday volume observations.
    """
    today = datetime.now(IST).date()
    first, last = _window(start, end, today)
    if not 1 <= len(symbols) <= 20 or not all(isinstance(s, str) for s in symbols):
        raise BrokerError("Choose 1–20 NSE stocks for FYERS history")
    names = list(dict.fromkeys(ticker(s) for s in symbols))
    if broker.provider != "fyers":
        raise BrokerError("FYERS history requires the read-only FYERS adapter")
    previous = trading_days(first - timedelta(days=800), first - timedelta(days=1))
    volume_start = previous[-VOLUME_SESSIONS]
    days = trading_days(volume_start, last)
    history = {}
    tapes = {}
    for name in names:
        daily = _history(broker, name, previous[-WARMUP], last, daily=True)
        if not daily:
            raise BrokerError(f"FYERS returned no completed daily candles for {name}")
        for i, bar in enumerate(daily):
            _volume(
                bar, [item["volume"] for item in daily[max(0, i - VOLUME_SESSIONS) : i]]
            )
        intraday = _history(broker, name, volume_start, last, daily=False)
        if not intraday or (last < today and intraday[-1]["time"][:10] < start):
            raise BrokerError(f"FYERS returned no five-minute history for {name}")
        history[name] = daily
        tapes[name] = _sessions(intraday, daily, days)
    return history, tapes
