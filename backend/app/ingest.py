"""NSE cash CSV validation, corporate actions and exchange-aware quality checks.

Raw observations remain immutable under adjustment. A split takes effect only
at the ex-date, so an earlier as-of scan never uses a later corporate action.
"""

import csv
import io
import math
import re
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .calendar_nse import IST, bar_times, is_session, sessions, trading_days

Interval = Literal["1d", "5m"]
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 50_000
_SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9&._-]{0,31}")
_PRICES = ("open", "high", "low", "close")


def ticker(value: str) -> str:
    symbol = value.strip().upper()
    if symbol.startswith("NSE:") and symbol.endswith("-EQ"):
        symbol = symbol[4:-3]
    if not _SYMBOL.fullmatch(symbol):
        raise ValueError("Invalid NSE symbol")
    return symbol


class Adjustment(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    symbol: str = Field(min_length=1, max_length=40)
    ex_date: date
    price_factor: float = Field(ge=0.0001, le=10_000)
    volume_factor: float = Field(1, ge=0.0001, le=10_000)


def apply_action(actions: dict, change: Adjustment) -> dict:
    """Replace an action, or remove it by setting both factors to 1."""
    if not is_session(change.ex_date):
        raise ValueError("Ex-date must be an NSE session")
    values = dict(actions)
    key = change.ex_date.isoformat()
    if change.price_factor == change.volume_factor == 1:
        values.pop(key, None)
    else:
        values[key] = {"price": change.price_factor, "volume": change.volume_factor}
    for field in ("price", "volume"):
        lower = upper = 1.0
        for stamp in sorted(values):
            factor = values[stamp][field]
            lower, upper = min(lower * factor, 1), max(upper * factor, 1)
            if lower < 1e-8 or upper > 1e8:
                raise ValueError("Combined adjustment is out of range")
    return values


def adjusted(stamp: str, data: dict, actions: dict, as_of: str) -> dict:
    result = {"time": stamp, **data}
    if actions:
        price, volume = 1.0, 1.0
        for key, factors in actions.items():
            if stamp[:10] < key <= as_of:
                price *= factors["price"]
                volume *= factors["volume"]
        for field in _PRICES:
            result[field] *= price
        result["volume"] = round(result["volume"] * volume)
    return result


@lru_cache(maxsize=2048)
def _close_times(day: date, interval: Interval) -> tuple[datetime, ...]:
    if interval == "1d":
        spans = sessions(day)
        return (datetime.combine(day, spans[-1][1], tzinfo=IST),) if spans else ()
    return tuple(start + timedelta(minutes=5) for start in bar_times(day))


def _stamp(value: str, interval: Interval, now: datetime) -> str:
    if interval == "1d":
        day = date.fromisoformat(value)
        closes = _close_times(day, interval)
        if not closes:
            raise ValueError("Not a trading day")
        instant = closes[0]
    else:
        instant = datetime.fromisoformat(value)
        instant = (
            instant.astimezone(IST) if instant.tzinfo else instant.replace(tzinfo=IST)
        )
        if instant not in _close_times(instant.date(), interval):
            raise ValueError("Expected an NSE five-minute close")
    if instant.year < 1900 or instant > now:
        raise ValueError("Only completed candles can be imported")
    return instant.isoformat()[: 10 if interval == "1d" else 16]


def _observation(row: dict) -> dict:
    values = {k: float(row[k]) for k in _PRICES}
    if not all(math.isfinite(v) and 0.0001 <= v <= 1e9 for v in values.values()):
        raise ValueError("Price out of range")
    if not all(values["low"] <= values[k] <= values["high"] for k in ("open", "close")):
        raise ValueError("Inconsistent high or low")
    volume = int(row["volume"])
    if not 0 <= volume <= 10**15:
        raise ValueError("Volume out of range")
    return {**values, "volume": volume}


def csv_records(
    body: bytes, *, interval: Interval | None = None, now: datetime | None = None
) -> tuple[list[dict], dict]:
    """Normalize an entire CSV before writing any records. Null interval imports instruments."""
    now = now or datetime.now(IST)
    if len(body) > MAX_BYTES:
        raise ValueError("CSV exceeds 8 MiB")
    try:
        source = io.StringIO(body.decode("utf-8-sig"), newline="")
        reader = csv.DictReader(source, strict=True)
        headers = [h.strip().lower() for h in reader.fieldnames or []]
        if len(headers) != len(set(headers)):
            raise ValueError("Duplicate CSV headers")
        if "name of company" in headers and "name" not in headers:
            headers[headers.index("name of company")] = "name"
        reader.fieldnames = headers
        required = (
            {"symbol", "time", *_PRICES, "volume"} if interval else {"symbol", "name"}
        )
        if missing := required.difference(headers):
            raise ValueError("Missing columns: " + ", ".join(sorted(missing)))
        records = {}
        skipped = duplicates = 0
        for count, row in enumerate(reader, start=1):
            if count > MAX_ROWS:
                raise ValueError(f"Upload at most {MAX_ROWS} rows at a time")
            try:
                if None in row or None in row.values():
                    raise ValueError
                fields = {k: v.strip() for k, v in row.items()}
                if fields.get("series", "EQ").upper() != "EQ":
                    skipped += 1
                    continue
                symbol = ticker(fields["symbol"])
                if interval:
                    stamp = _stamp(fields["time"], interval, now)
                    item = {
                        "symbol": symbol,
                        "resolution": interval,
                        "stamp": stamp,
                        "data": _observation(fields),
                    }
                    key = (symbol, stamp)
                else:
                    name = fields["name"]
                    sector = fields.get("sector") or "Unclassified"
                    if (
                        not name
                        or len(name) > 160
                        or len(sector) > 100
                        or not (name + sector).isprintable()
                    ):
                        raise ValueError
                    item = {"symbol": symbol, "name": name, "sector": sector}
                    key = (symbol, "")
            except (KeyError, ValueError, OverflowError) as exc:
                expected = (
                    "completed NSE time and valid OHLCV"
                    if interval
                    else "valid symbol, company and sector"
                )
                raise ValueError(
                    f"Invalid CSV row {reader.line_num}, expected {expected}"
                ) from exc
            if key in records:
                if records[key] != item:
                    raise ValueError(
                        f"Conflicting duplicate on CSV row {reader.line_num}"
                    )
                duplicates += 1
            records[key] = item
    except (csv.Error, UnicodeError) as exc:
        raise ValueError("Expected UTF-8 CSV") from exc
    if not records:
        raise ValueError("No equity rows to import")
    return list(records.values()), {
        "accepted": len(records),
        "duplicates": duplicates,
        "skipped": skipped,
    }


def quality(
    stamps: set[str], start: date, end: date, interval: Interval, as_of: datetime
) -> dict:
    """Report gaps over completed sessions and the freshness of the final observation."""
    expected = [
        close.isoformat()[: 10 if interval == "1d" else 16]
        for day in trading_days(start, end)
        for close in _close_times(day, interval)
        if close <= as_of
    ]
    missing = [stamp for stamp in expected if stamp not in stamps]
    return {
        "interval": interval,
        "start": start,
        "end": end,
        "observed": len(expected) - len(missing),
        "expected": len(expected),
        "latest": max(stamps, default=None),
        "expected_latest": expected[-1] if expected else None,
        "stale": bool(expected and expected[-1] not in stamps),
        "missing_count": len(missing),
        "missing": missing[:100],
    }
