"""Event-driven research on demo or observed FYERS OHLCV sessions.

The scanner sees each completed daily candle. Its setups only become eligible
on the next session. Entries, allocation, fills and exits go through the exact
paper engine used for replay. No forced liquidation or fills at a future price.
"""

from datetime import date
from functools import lru_cache

from .analytics import metrics
from .calendar_nse import is_session
from .engine import (
    Account,
    RiskConfig,
    mark_equity,
    new_account,
    process,
    reconcile,
    summary,
)
from .fyers_data import SPREAD_PCT, Tapes
from .market import demo, intraday
from .scanner import ScannerConfig, timeline
from .signals import EntryConfig

_NOTES = (
    "The supplied universe can have survivorship bias. "
    "Signals use prior-session setups. Fees and slippage are estimates. "
    "Equity and drawdown use closing marks, including unsold positions. "
    "Sharpe uses daily returns, 252 sessions and a zero risk-free rate. "
    "A holdout starts with fresh capital and uses earlier bars only for warm-up."
)


DISCLOSURE = (
    "Simulation only. Five-minute paths and volume allocation are synthesized from daily candles. "
    + _NOTES
)
FYERS_DISCLOSURE = (
    "Simulated fills on FYERS five-minute candles. Historical bid/ask quotes are unavailable. "
    f"Assumed spread: {SPREAD_PCT:g}% of price. High/low order is unknown. "
    "Entries are evaluated at candle close. Missing bars cannot trigger fills and positions "
    "carry the latest observed price until another quote arrives. " + _NOTES
)


def _candidates(history: dict, scanner: ScannerConfig, first: str, last: str) -> dict:
    """Store only actionable setups. Relative strength uses the whole universe."""
    return {
        day: {
            s["symbol"]: s
            for s in scans
            if s["status"] in ("Valid VCP", "Near breakout")
        }
        for day, scans in timeline(history, scanner, start=first, end=last)
    }


@lru_cache(maxsize=8)
def _demo_candidates(settings: str, first: str, last: str) -> dict:
    # Only the deterministic, read-only demo fixture can be reused across runs.
    return _candidates(
        demo()[0], ScannerConfig.model_validate_json(settings), first, last
    )


def _session(
    accounts: list[Account],
    day: str,
    history: dict,
    indices: dict,
    setups: dict,
    risk: RiskConfig,
    entry: EntryConfig,
    tapes: Tapes | None,
) -> None:
    """Read observed bars when supplied. Only the demo generates intraday events."""
    active = set(setups) | {
        p["symbol"] for account in accounts for p in account.positions
    }
    for account in accounts:
        active.update(account.pending)
    intervals: dict[str, dict] = {}
    for symbol in sorted(active):
        index = indices[symbol].get(day)
        if index is None:
            continue  # missing bars never stand in for a fill
        if tapes is None:
            candles = history[symbol][max(0, index - 20) : index + 1]
            bars = intraday(candles, len(candles) - 1, symbol)
        else:
            bars = tapes[symbol].get(day, [])
        for bar in bars:
            if bar["time"][:10] != day:
                raise ValueError("Intraday candle is outside its session")
            intervals.setdefault(bar["time"], {})[symbol] = bar
    for account in accounts:
        before = len(account.equity_curve)
        for timestamp in sorted(intervals):
            process(account, intervals[timestamp], setups, risk, entry)
        # Store one closing observation per session, including days with no trades.
        del account.equity_curve[before:]
        mark_equity(account, day)


def _validate(start: str, end: str, split: str | None) -> None:
    for when in [start, end] + ([] if split is None else [split]):
        if date.fromisoformat(when).isoformat() != when:
            raise ValueError("Use YYYY-MM-DD dates")
    if start > end:
        raise ValueError("Start must be on or before end")
    if split is not None and not start < split <= end:
        raise ValueError(
            "Holdout must start after the first day and within the selected range"
        )


def run(
    history: dict[str, list[dict]],
    scanner: ScannerConfig,
    entry: EntryConfig,
    risk: RiskConfig,
    start: str,
    end: str,
    symbols: list[str],
    *,
    split: str | None = None,
    tapes: Tapes | None = None,
) -> dict:
    """Simulate all selected symbols in a single, shared paper account.

    A split adds an independent out-of-sample account that starts flat at
    `split`. The main result always spans the full requested date range.
    """
    _validate(start, end, split)
    selected = set(symbols or history)
    if unknown := selected.difference(history):
        raise ValueError(f"Unknown symbols: {', '.join(sorted(unknown))}")
    indices = {
        s: {bar["time"]: i for i, bar in enumerate(history[s]) if bar["time"] <= end}
        for s in selected
    }
    available = {d for index in indices.values() for d in index}
    calendar = sorted(d for d in available if is_session(date.fromisoformat(d)))
    days = [d for d in calendar if start <= d <= end]
    if not days:
        raise ValueError("No trading sessions available in this date range")
    if split is not None and not days[0] < split <= days[-1]:
        raise ValueError("Both sample segments must include a trading session")

    # Look up scans by the previous *market* date, even with suspended stocks.
    market_dates = sorted(
        {b["time"] for bars in history.values() for b in bars if b["time"] <= end}
    )
    market_dates = [d for d in market_dates if is_session(date.fromisoformat(d))]
    prior = dict(zip(market_dates[1:], market_dates[:-1], strict=True))
    first_scan = prior.get(days[0], days[0])
    last_scan = prior.get(days[-1], days[-1])
    if tapes is None and any(
        bars and bars[0].get("source") == "fyers" for bars in history.values()
    ):
        raise ValueError("FYERS daily candles require observed intraday history")
    if tapes is not None:
        for symbol in sorted(selected):
            series = tapes.get(symbol, {})
            if not any(series.get(d) for d in days if d in indices[symbol]):
                raise ValueError(
                    f"No completed FYERS intraday sessions for {symbol} in the selected period"
                )
            for day in days:
                for candle in series.get(day, ()):
                    if candle["time"][:10] != day or candle.get("source") != "fyers":
                        raise ValueError(
                            "Expected observed FYERS five-minute bars from the selected day"
                        )
    if tapes is None and demo.cache_info().currsize and history is demo()[0]:
        candidates = _demo_candidates(scanner.model_dump_json(), first_scan, last_scan)
    else:
        candidates = _candidates(history, scanner, first_scan, last_scan)

    full = new_account(risk)
    holdout = None
    in_sample = None
    for day in days:
        if split and day >= split and holdout is None:
            in_sample = metrics(full, risk)
            holdout = new_account(risk)
        yesterday = prior.get(day)
        setups = {
            s: result
            for s, result in candidates.get(yesterday, {}).items()
            if s in selected and yesterday in indices[s]
        }
        accounts = [full, holdout] if holdout else [full]
        _session(accounts, day, history, indices, setups, risk, entry, tapes)

    for account in [full, holdout]:
        if account is not None and not reconcile(account)["ok"]:
            raise RuntimeError("Paper ledger did not reconcile")
    return {
        **metrics(full, risk),
        "summary": summary(full, risk),
        "journal": full.trades,
        "in_sample": in_sample,
        "out_of_sample": metrics(holdout, risk) if holdout else None,
        "start": days[0],
        "end": days[-1],
        "split": split,
        "positions": full.positions,
        "orders": full.orders,
        "signals": full.signals,
        "provider": "fyers" if tapes is not None else "demo",
        "disclosure": FYERS_DISCLOSURE if tapes is not None else DISCLOSURE,
    }
