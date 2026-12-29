"""Deterministic synthetic NSE fixtures.

Prices and volumes here do not represent historical quotes. Only OHLCV
observations (never scenario labels) reach the scanner or execution model.
Daily bars are final for their session. Intraday times are close times in IST.
"""

from datetime import date, timedelta
from functools import cache, lru_cache
from zlib import crc32

import numpy as np

from .calendar_nse import bar_times, trading_days

Bar = dict
DEMO_DATE = "2026-06-12"
# Nominal price anchors chosen for a spread of ticket sizes, not market data.
_INSTRUMENTS = {
    "RELIANCE": ("Reliance Industries", "Energy", 1480),
    "HDFCBANK": ("HDFC Bank", "Financials", 925),
    "INFY": ("Infosys", "Technology", 1640),
    "TCS": ("Tata Consultancy Services", "Technology", 3530),
    "TATAMOTORS": ("Tata Motors", "Automobiles", 795),
    "SBIN": ("State Bank of India", "Financials", 810),
    "LT": ("Larsen & Toubro", "Industrials", 3715),
    "SUNPHARMA": ("Sun Pharmaceutical", "Healthcare", 1790),
    "M&M": ("Mahindra & Mahindra", "Automobiles", 3140),
    "BAJFINANCE": ("Bajaj Finance", "Financials", 935),
    "ITC": ("ITC", "Consumer staples", 439),
    "AXISBANK": ("Axis Bank", "Financials", 1135),
    "KOTAKBANK": ("Kotak Mahindra Bank", "Financials", 1835),
    "MARUTI": ("Maruti Suzuki India", "Automobiles", 12540),
    "TITAN": ("Titan Company", "Consumer goods", 3560),
    "WIPRO": ("Wipro", "Technology", 278),
    "ICICIBANK": ("ICICI Bank", "Financials", 1390),
    "BHARTIARTL": ("Bharti Airtel", "Telecom", 1860),
    "HINDUNILVR": ("Hindustan Unilever", "Consumer staples", 2420),
    "JSWSTEEL": ("JSW Steel", "Metals", 1050),
    "NTPC": ("NTPC", "Power", 362),
    "ADANIENT": ("Adani Enterprises", "Industrials", 2510),
    "ONGC": ("Oil & Natural Gas Corp.", "Energy", 255),
    "GRASIM": ("Grasim Industries", "Materials", 2840),
    "HINDALCO": ("Hindalco Industries", "Metals", 670),
    "TECHM": ("Tech Mahindra", "Technology", 1585),
    "TATASTEEL": ("Tata Steel", "Metals", 165),
    "POWERGRID": ("Power Grid Corp.", "Power", 291),
    "DRREDDY": ("Dr. Reddy’s Laboratories", "Healthcare", 1280),
    "NESTLEIND": ("Nestlé India", "Consumer staples", 2395),
    "ASIANPAINT": ("Asian Paints", "Consumer goods", 2410),
    "COALINDIA": ("Coal India", "Mining", 401),
    "BEL": ("Bharat Electronics", "Industrials", 385),
    "EICHERMOT": ("Eicher Motors", "Automobiles", 5650),
    "CIPLA": ("Cipla", "Healthcare", 1520),
    "APOLLOHOSP": ("Apollo Hospitals", "Healthcare", 7220),
    "INDUSINDBK": ("IndusInd Bank", "Financials", 850),
    "TRENT": ("Trent", "Consumer goods", 5710),
    "JIOFIN": ("Jio Financial Services", "Financials", 315),
    "HCLTECH": ("HCL Technologies", "Technology", 1705),
    "SHRIRAMFIN": ("Shriram Finance", "Financials", 680),
    "BAJAJ-AUTO": ("Bajaj Auto", "Automobiles", 8580),
    "TATACONSUM": ("Tata Consumer Products", "Consumer staples", 1083),
    "ULTRACEMCO": ("UltraTech Cement", "Materials", 12000),
    "ADANIPORTS": ("Adani Ports", "Industrials", 1425),
    "ETERNAL": ("Eternal", "Consumer goods", 263),
    "HEROMOTOCO": ("Hero MotoCorp", "Automobiles", 4560),
    "BAJAJFINSV": ("Bajaj Finserv", "Financials", 1950),
    "BHEL": ("Bharat Heavy Electricals", "Industrials", 243),
    "SBILIFE": ("SBI Life Insurance", "Financials", 1830),
    "HAL": ("Hindustan Aeronautics", "Industrials", 4860),
    "DABUR": ("Dabur India", "Consumer staples", 533),
    "PIDILITIND": ("Pidilite Industries", "Materials", 3030),
    "GODREJCP": ("Godrej Consumer Products", "Consumer staples", 1195),
    "DMART": ("Avenue Supermarts", "Consumer staples", 4230),
    "IRCTC": ("IRCTC", "Travel", 815),
    "GAIL": ("GAIL India", "Energy", 195),
    "TATAPOWER": ("Tata Power", "Power", 414),
    "VEDL": ("Vedanta", "Metals", 459),
    "BPCL": ("Bharat Petroleum", "Energy", 338),
}
NAMES = {symbol: values[0] for symbol, values in _INSTRUMENTS.items()}
SECTORS = {symbol: values[1] for symbol, values in _INSTRUMENTS.items()}


def _seed(text: str) -> int:
    return crc32(text.encode("ascii"))


def _history(symbol: str, n: int, days: list[str]) -> list[Bar]:
    """Create distinct prior rallies and tightening bases within noisy trends."""
    count = len(days)
    rng = np.random.default_rng(_seed(symbol))
    noise = rng.normal(0.00025, rng.uniform(0.009, 0.018), count)
    noise += np.random.default_rng(315).normal(0, 0.004, count)
    close = np.exp(noise.cumsum())
    scale = _INSTRUMENTS[symbol][2]
    average = max(450_000, 3_200_000_000 / scale)
    if symbol == "BPCL":  # A thin market for liquidity filtering.
        average = 10_000
    volumes = average * rng.lognormal(-0.02, 0.23, count)
    gaps = rng.normal(0, 0.0035, count)
    wicks = rng.uniform(0.002, 0.011, (2, count))
    events: dict[int, tuple[float, bool]] = {}

    def base(d: int, *, outcome: str = "rally") -> None:
        # A noisy bridge up to the left high, then shrinking pullbacks.
        pivot = close[d - 171] * (
            rng.uniform(2.02, 2.28) if d == count else rng.uniform(1.59, 1.88)
        )
        returns = rng.normal(0, 0.013, 115).cumsum()
        returns -= np.linspace(0, returns[-1], len(returns))
        close[d - 170 : d - 55] = np.linspace(
            close[d - 171], pivot * 0.97, 115
        ) * np.exp(returns)
        first = rng.uniform(0.16, 0.235)
        second = first * rng.uniform(0.42, 0.60)
        third = second * rng.uniform(0.40, 0.61)
        last = rng.uniform(0.986, 0.998)
        if outcome == "loose":
            third = second * 1.4
        elif outcome == "forming":
            third = 0.014
        elif outcome == "valid":
            last = 0.973
        elif outcome == "broken":
            last = 1.007
        days_back = np.array([55, 42, 30, 21, 13, 7, 1])
        levels = [1.005, 1 - first, 0.991, 1 - second, 0.996, 1 - third, last]
        curve = np.interp(np.arange(-55, 0), -days_back, levels)
        curve += np.linspace(0.006, 0.0015, 55) * rng.normal(size=55)
        curve[55 - days_back] = levels
        close[d - 55 : d] = pivot * curve
        volumes[d - 55 : d] *= np.linspace(1.55, 0.26, 55)
        gaps[d - 55 : d] *= 0.35
        wicks[:, d - 55 : d] *= np.linspace(0.93, 0.23, 55)
        if outcome == "forming":
            volumes[d - 7 : d] *= 3.5
        if outcome == "broken":
            volumes[d - 1] = average * 3.2
        if d < count:
            failed = outcome == "failure"
            new_close = pivot * (0.951 if failed else 1.074)
            close[d:] *= new_close / close[d]
            volumes[d] = average * rng.uniform(2.6, 4.7)
            events[d] = (pivot, failed)

    # Repeat at staggered dates to exercise multi-position backtests and
    # out-of-sample runs. Events do not encode the scanner's eligibility.
    if n < 10:
        base(265 + n * 14, outcome="failure" if n % 3 == 1 else "rally")
        base(count, outcome={5: "valid", 8: "loose", 9: "forming"}.get(n, "rally"))
    elif n < 38:
        base(269 + ((n - 10) // 2) * 21, outcome="failure" if n % 3 == 0 else "rally")
    elif n == 40:
        base(count, outcome="broken")

    open_ = np.r_[close[0], close[:-1]] * (1 + gaps)
    high = np.maximum(close, open_) * (1 + wicks[0])
    low = np.minimum(close, open_) * (1 - wicks[1])
    for d, (pivot, failed) in events.items():
        open_[d] = pivot * 0.996
        high[d] = pivot * (1.016 if failed else 1.082)
        low[d] = pivot * (0.942 if failed else 0.991)

    # Scale the entire stock consistently and round synthetic observations.
    factor = scale / close[-1] * rng.uniform(0.965, 1.035)
    o, h, l, c = np.round(np.stack([open_, high, low, close]) * factor, 2).tolist()
    vol = np.round(volumes).astype(int).tolist()
    spread = round(0.41 if symbol == "BPCL" else rng.uniform(0.015, 0.11), 3)
    return [
        {
            "time": day,
            "open": o[i],
            "high": h[i],
            "low": l[i],
            "close": c[i],
            "volume": vol[i],
            "rvol": round(vol[i] * min(i, 20) / sum(vol[max(0, i - 20) : i]), 3)
            if i
            else 0.0,
            "spread": spread,
        }
        for i, day in enumerate(days)
    ]


@lru_cache(maxsize=1024)
def _times(day: str) -> tuple[str, ...]:
    return tuple(
        (stamp + timedelta(minutes=5)).isoformat(timespec="minutes")[:16]
        for stamp in bar_times(date.fromisoformat(day))
    )


@lru_cache(maxsize=8192)
def _volume_by_time(symbol: str, day: str, total: int) -> dict[str, int]:
    """Allocate exact daily volume over a noisy U-shaped volume profile."""
    times = _times(day)
    if not times:
        return {}
    rng = np.random.default_rng(_seed(f"{symbol}/{day}/volume"))
    weights = (0.74 + np.linspace(-1, 1, len(times)) ** 4 * 1.7) * rng.lognormal(
        0, 0.17, len(times)
    )
    cumulative = np.rint(total * weights.cumsum() / weights.sum()).astype(int)
    slices = np.diff(cumulative, prepend=0).tolist()
    return {t[11:]: v for t, v in zip(times, slices, strict=True)}


def _slice_day(
    symbol: str, daybar: Bar, prior: list[Bar], path: dict[int, float] | None = None
) -> list[Bar]:
    """Split a synthetic daily bar; never use observations from another future session."""
    day = daybar["time"]
    stamps = _times(day)
    size = len(stamps)
    if not size:
        return []
    rng = np.random.default_rng(_seed(f"{symbol}/{day}/price"))
    if path is None:
        # Visit both extremes and close at the daily close.
        a, b = daybar["low"], daybar["high"]
        if daybar["open"] > daybar["close"]:
            a, b = b, a
        path = {
            0: daybar["open"],
            int(size * rng.uniform(0.09, 0.34)): a,
            int(size * rng.uniform(0.59, 0.91)): b,
            size: daybar["close"],
        }
    price = np.interp(np.arange(size + 1), list(path), list(path.values()))
    wiggle = min(price[0] * 0.0012, (max(path.values()) - min(path.values())) / 17)
    price += rng.normal(0, wiggle, size + 1)
    price[list(path)] = list(path.values())
    price = price.clip(min(path.values()), max(path.values()))
    wick = rng.uniform(0.1, 1, (2, size)) * wiggle
    highs = np.minimum(np.maximum(price[1:], price[:-1]) + wick[0], max(path.values()))
    lows = np.maximum(np.minimum(price[1:], price[:-1]) - wick[1], min(path.values()))
    prices = np.round(np.stack([price[:-1], highs, lows, price[1:]]), 2).T.tolist()
    profile = _volume_by_time(symbol, day, daybar["volume"])
    baselines = [_volume_by_time(symbol, b["time"], b["volume"]) for b in prior[-20:]]
    bars = []
    for stamp, (o, h, l, c) in zip(stamps, prices, strict=True):
        clock = stamp[11:]
        observations = [profile[clock] for profile in baselines if clock in profile]
        volume = profile[clock]
        rvol = (
            round(volume * len(observations) / sum(observations), 3)
            if sum(observations)
            else 0.0
        )
        bars.append(
            {
                "time": stamp,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": volume,
                "rvol": rvol,
                "spread": daybar.get("spread", 0.08),
                "path": "OLHC" if c >= o else "OHLC",
            }
        )
    return bars


def intraday(bars: list[Bar], index: int, symbol: str) -> list[Bar]:
    """Reconstruct a simulated session, never a claim about actual tick order."""
    if index < 0:
        raise IndexError("Use a nonnegative session index")
    return _slice_day(symbol, bars[index], bars[max(0, index - 20) : index])


def _replay(symbol: str, bars: list[Bar]) -> list[Bar]:
    previous = bars[-1]["close"]
    pivot = max(b["high"] for b in bars[-16:-9])
    # Keys are bar counts since the 09:15 open, values are relative to resistance.
    tracks = {
        "RELIANCE": (
            3.1,
            {
                0: 0.996,
                3: 0.998,
                4: 1.004,
                7: 1.008,
                15: 1.027,
                22: 1.041,
                28: 1.032,
                42: 1.071,
                54: 1.056,
                75: 1.074,
            },
        ),
        "HDFCBANK": (
            2.7,
            {
                0: 0.993,
                6: 0.996,
                8: 1.005,
                11: 1.011,
                16: 0.993,
                21: 0.963,
                38: 0.972,
                75: 0.958,
            },
        ),
        "INFY": (
            3.4,
            {
                0: 0.986,
                12: 0.992,
                22: 0.999,
                23: 1.005,
                35: 1.019,
                48: 1.044,
                62: 1.071,
                75: 1.052,
            },
        ),
        "TCS": (2.8, {0: 1.041, 11: 1.05, 40: 1.008, 75: 1.019}),
        "TATAMOTORS": (0.41, {0: 0.992, 11: 1.004, 20: 1.008, 43: 0.989, 75: 0.983}),
        "SBIN": (1.1, {0: 0.971, 20: 0.975, 33: 0.967, 75: 0.993}),
        "LT": (2.3, {0: 0.941, 15: 0.927, 40: 0.947, 75: 0.934}),
        "SUNPHARMA": (2.1, {0: 0.991, 17: 0.988, 42: 0.998, 44: 1.007, 75: 1.019}),
    }
    if symbol in tracks:
        multiplier, shape = tracks[symbol]
        path = {k: pivot * val for k, val in shape.items()}
    else:
        rng = np.random.default_rng(_seed(f"{symbol}/replay"))
        path = dict(
            zip(
                [0, 12, 30, 58, 75],
                previous * (1 + rng.normal(0, 0.009, 5).cumsum()),
                strict=True,
            )
        )
        multiplier = rng.uniform(0.6, 1.6)
    volume = round(sum(b["volume"] for b in bars[-20:]) * multiplier / 20)
    replay = {"time": DEMO_DATE, "volume": volume, "spread": bars[-1]["spread"]}
    return _slice_day(symbol, replay, bars, path)


@cache
def demo() -> tuple[dict[str, list[Bar]], dict[str, list[Bar]]]:
    """Shared read-only fixtures. Always truncate replay before returning to clients."""
    days = [
        day.isoformat()
        for day in trading_days(date(2023, 12, 1), date.fromisoformat(DEMO_DATE))
    ][-601:-1]
    history = {symbol: _history(symbol, i, days) for i, symbol in enumerate(NAMES)}
    return history, {symbol: _replay(symbol, bars) for symbol, bars in history.items()}
