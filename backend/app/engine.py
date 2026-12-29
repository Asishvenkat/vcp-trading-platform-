"""Long-only, delivery-style paper ledger. No network, wall clock, or broker keys.

Orders are immediate-or-cancel. Slippage and expenses are deterministic estimates,
not exchange fee schedules. Cash and P&L settle to the nearest paise at every fill.
The same state transitions run on market replay and historical events.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .signals import EntryConfig, evaluate


class RiskConfig(BaseModel):
    """Rates are percentage points unless explicitly labelled basis points."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    charge_version: int = Field(1, ge=1)
    stt_buy_bps: float = Field(0, ge=0, le=500)
    stt_sell_bps: float = Field(0, ge=0, le=500)
    exchange_bps: float = Field(0, ge=0, le=500)
    stamp_bps: float = Field(0, ge=0, le=500)
    gst_pct: float = Field(0, ge=0, le=100)
    spread_bps: float = Field(0, ge=0, le=500)
    latency_seconds: int = Field(0, ge=0, le=3600)
    weekly_loss_pct: float = Field(100, gt=0, le=100)
    drawdown_limit_pct: float = Field(100, gt=0, le=100)
    sector_limit_pct: float = Field(100, gt=0, le=100)
    capital: float = Field(1_000_000, ge=1_000, le=1_000_000_000)
    stop_mode: Literal["fixed", "atr", "swing"] = "fixed"
    stop_pct: float = Field(2, ge=0.1, le=50)
    atr_multiple: float = Field(2, ge=0.1, le=10)
    trailing_pct: float = Field(0, ge=0, le=50)
    target_pct: float = Field(6, ge=0.1, le=500)
    partial_at_pct: float = Field(3, ge=0, le=500)
    partial_sell_pct: float = Field(50, ge=0, le=100)
    breakeven_at_pct: float = Field(2, ge=0, le=500)
    risk_pct: float = Field(0.5, gt=0, le=100)
    max_trade_pct: float = Field(20, gt=0, le=100)
    max_positions: int = Field(5, ge=1, le=100)
    max_daily_loss_pct: float = Field(2, gt=0, le=100)
    max_daily_trades: int = Field(8, ge=1, le=500)
    max_exposure_pct: float = Field(80, gt=0, le=100)
    cooldown_minutes: int = Field(30, ge=0, le=1440)
    brokerage_bps: float = Field(3, ge=0, le=100)
    expenses_bps: float = Field(12, ge=0, le=100)
    slippage_bps: float = Field(5, ge=0, le=500)
    participation_pct: float = Field(5, gt=0, le=100)


class Account(BaseModel):
    """Self-contained, JSON-round-trippable account. Newest records first."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    sectors: dict[str, str] = Field(default_factory=dict)
    capital: float
    cash: float
    auto: bool = True
    halted: bool = False
    positions: list[dict] = Field(default_factory=list)
    orders: list[dict] = Field(default_factory=list)
    trades: list[dict] = Field(default_factory=list)
    signals: list[dict] = Field(default_factory=list)
    events: list[dict] = Field(default_factory=list)
    equity_curve: list[dict] = Field(default_factory=list)
    day: str = ""
    day_start: float = 0
    day_trades: int = 0
    day_locked: bool = False
    realized: float = 0
    fees: float = 0
    last_bars: dict[str, str] = Field(default_factory=dict)
    cooldown_until: str = ""
    session_opens: dict[str, float] = Field(default_factory=dict)
    blocked: set[str] = Field(default_factory=set)
    signaled: set[str] = Field(default_factory=set)
    consumed: dict[str, tuple[str, int]] = Field(default_factory=dict)


def new_account(risk: RiskConfig) -> Account:
    capital = round(risk.capital, 2)
    return Account(capital=capital, cash=capital, day_start=capital)


def _position(account: Account, symbol: str) -> dict | None:
    return next((p for p in account.positions if p["symbol"] == symbol), None)


def _value(account: Account) -> float:
    return round(sum(p["qty"] * p["price"] for p in account.positions), 2)


def _equity(account: Account) -> float:
    return round(account.cash + _value(account), 2)


def summary(account: Account, risk: RiskConfig) -> dict:
    exposure = _value(account)
    equity = round(account.cash + exposure, 2)
    return {
        "capital": account.capital,
        "cash": account.cash,
        "equity": equity,
        "realized": account.realized,
        "unrealized": round(equity - account.capital - account.realized, 2),
        "day_pnl": round(equity - account.day_start, 2),
        "day_trades": account.day_trades,
        "fees": account.fees,
        "exposure": exposure,
        "exposure_pct": round(100 * exposure / equity, 2) if equity else 0,
        "day_locked": account.day_locked,
        "remaining_trades": max(0, risk.max_daily_trades - account.day_trades),
    }


def reconcile(account: Account) -> dict:
    """Independently rebuild balances from the fill journal. No automatic repairs."""
    inventory: dict[str, int] = {}
    cash = account.capital
    issues = []
    for item in reversed(account.orders):
        signed = item["filled"] * (1 if item["side"] == "BUY" else -1)
        symbol = item["symbol"]
        inventory[symbol] = inventory.get(symbol, 0) + signed
        cash = round(cash - signed * item["price"] - item["fees"], 2)
        if inventory[symbol] < 0:
            issues.append(f"Unmatched sale of {symbol}")
    holdings = {p["symbol"]: p["qty"] for p in account.positions}
    if len(holdings) != len(account.positions) or holdings != {
        s: n for s, n in inventory.items() if n
    }:
        issues.append("Position quantities differ from fills")
    if cash != account.cash:
        issues.append("Cash differs from fills")
    gain = sum(t["pnl"] for t in account.trades)
    if round(gain, 2) != account.realized or round(
        account.capital + gain + sum(p["unrealized"] for p in account.positions), 2
    ) != _equity(account):
        issues.append("Trade journal differs from account value")
    if account.fees != round(sum(item["fees"] for item in account.orders), 2):
        issues.append("Fee total differs from fills")
    return {"ok": not issues, "issues": issues, "cash": cash, "positions": holdings}


def _event(
    account: Account, time: str, kind: str, message: str, symbol: str = ""
) -> None:
    account.events.insert(
        0,
        {
            "id": f"E{len(account.events) + 1:05d}",
            "time": time,
            "kind": kind,
            "message": message,
            "symbol": symbol,
        },
    )


def _session(account: Account, time: str) -> None:
    """Carry the prior close as the next session's loss baseline, including gaps."""
    today = time[:10]
    if today < account.day:
        raise ValueError("Cannot process a past session")
    if today != account.day:
        account.day = today
        account.day_start = _equity(account)
        account.day_trades = 0
        account.day_locked = False
        account.session_opens.clear()
        account.blocked.clear()
        account.signaled.clear()
        account.consumed.clear()
        for signal in account.signals:
            if signal["status"] == "Active":
                signal["status"] = "Expired"


def _loss_guard(account: Account, time: str, risk: RiskConfig) -> None:
    if not account.day_locked and _equity(account) <= account.day_start * (
        1 - risk.max_daily_loss_pct / 100
    ):
        account.day_locked = True
        _event(
            account,
            time,
            "loss_limit",
            "Daily loss limit reached. New entries blocked for this session.",
        )


def mark_equity(account: Account, time: str) -> None:
    """Coalesce changes at the same timestamp into one equity observation."""
    _session(account, time)
    point = {"time": time, "equity": _equity(account)}
    if account.equity_curve and account.equity_curve[-1]["time"] == time:
        account.equity_curve[-1] = point
    else:
        account.equity_curve.append(point)


def _price_position(position: dict, price: float) -> None:
    position["price"] = round(price, 2)
    position["unrealized"] = round(
        (position["price"] - position["entry"]) * position["qty"]
        - position["entry_fees"],
        2,
    )


def levels(price: float, setup: dict, risk: RiskConfig) -> dict:
    """Return planned stop and target, using only information known at entry."""
    if risk.stop_mode == "atr":
        stop = price - risk.atr_multiple * setup.get("atr", 0)
    elif risk.stop_mode == "swing":
        stop = setup.get("swing_low", 0)
    else:
        stop = price * (1 - risk.stop_pct / 100)
    if not math.isfinite(stop) or not 0 < round(stop, 2) < price:
        raise ValueError(f"No valid {risk.stop_mode} stop below the entry price")
    return {
        "stop": round(stop, 2),
        "target": round(price * (1 + risk.target_pct / 100), 2),
    }


def _cost(price: float, qty: int, risk: RiskConfig, side="BUY") -> float:
    duty = risk.stt_sell_bps if side == "SELL" else risk.stt_buy_bps + risk.stamp_bps
    fees = (risk.brokerage_bps + risk.exchange_bps) * (1 + risk.gst_pct / 100)
    return round(price * qty * (fees + duty + risk.expenses_bps) / 10000, 2)


def _execution_price(quote: float, spread: float, side: str, risk: RiskConfig) -> float:
    friction = (risk.slippage_bps + risk.spread_bps / 2) / 10_000 + spread / 200
    return max(
        0.01, round(quote * (1 + friction if side == "BUY" else 1 - friction), 2)
    )


def _buy_checks(
    account: Account,
    symbol: str,
    time: str,
    price: float,
    quote: float,
    spread: float,
    setup: dict,
    risk: RiskConfig,
    requested: int | None,
) -> tuple[int, dict]:
    if account.halted:
        raise ValueError("Emergency halt active")
    if _position(account, symbol):
        raise ValueError("Already holding this stock")
    if symbol in account.blocked:
        raise ValueError("Same-day re-entry blocked")
    if account.day_locked:
        raise ValueError("Daily loss limit reached")
    if account.cooldown_until and _as_clock(time) < account.cooldown_until:
        raise ValueError("Loss cooldown active")
    if len(account.positions) >= risk.max_positions:
        raise ValueError("Maximum simultaneous positions reached")
    if account.day_trades >= risk.max_daily_trades:
        raise ValueError("Daily trade limit reached")

    plan = levels(price, setup, risk)
    equity = _equity(account)
    if risk.drawdown_limit_pct < 100 or risk.weekly_loss_pct < 100:
        peak = max([account.capital] + [p["equity"] for p in account.equity_curve])
        monday = (
            (
                datetime.fromisoformat(time)
                - timedelta(days=datetime.fromisoformat(time).weekday())
            )
            .date()
            .isoformat()
        )
        baseline = next(
            (
                p["equity"]
                for p in reversed(account.equity_curve)
                if p["time"][:10] < monday
            ),
            account.capital,
        )
        if equity <= peak * (1 - risk.drawdown_limit_pct / 100):
            raise ValueError("Drawdown limit")
        if equity <= baseline * (1 - risk.weekly_loss_pct / 100):
            raise ValueError("Weekly loss limit")
    from .market import SECTORS

    def sector(s):
        return account.sectors.get(s, SECTORS.get(s, "Unclassified"))

    allocated = sum(
        p["price"] * p["qty"]
        for p in account.positions
        if sector(p["symbol"]) == sector(symbol)
    )
    stop_execution = _execution_price(plan["stop"], spread, "SELL", risk)
    exposure = _value(account)
    mark = round(quote, 2)

    def violation(qty: int) -> str | None:
        # Mirror settlement, including whole-order fee rounding. Use the
        # post-fill equity denominator for the marked portfolio exposure.
        debit = round(qty * price + _cost(price, qty, risk), 2)
        if debit > account.cash:
            return "Insufficient cash"
        if debit > equity * risk.max_trade_pct / 100 + 1e-8:
            return "Capital per trade exceeded"
        value_after = round(exposure + qty * mark, 2)
        equity_after = round(account.cash - debit + value_after, 2)
        if value_after > equity_after * risk.max_exposure_pct / 100 + 1e-8:
            return "Portfolio exposure exceeded"
        if allocated + qty * mark > equity_after * risk.sector_limit_pct / 100 + 1e-8:
            return "Sector exposure exceeded"
        # A gap through the stop can still lose more than this estimate.
        stop_net = round(
            qty * stop_execution - _cost(stop_execution, qty, risk, "SELL"), 2
        )
        if round(debit - stop_net, 2) > equity * risk.risk_pct / 100 + 1e-8:
            return "Risk budget exceeded"
        return None

    if issue := violation(requested or 1):
        raise ValueError(issue)
    if requested is not None:
        return requested, plan
    # All constraints tighten monotonically with quantity. Binary search
    # finds the largest affordable whole-share size using the same checks.
    lower = 1
    upper = round(account.cash * 100) // round(price * 100)
    while lower < upper:
        qty = (lower + upper + 1) // 2
        if violation(qty):
            upper = qty - 1
        else:
            lower = qty
    return lower, plan


def _as_clock(time: str) -> str:
    return time if len(time) > 10 else f"{time}T15:30"


def _after(time: str, minutes: int) -> str:
    return (
        datetime.fromisoformat(_as_clock(time)) + timedelta(minutes=minutes)
    ).isoformat(timespec="minutes")


def _apply_buy(account: Account, item: dict, plan: dict) -> None:
    qty, price, fees = item["filled"], item["price"], item["fees"]
    account.cash = round(account.cash - qty * price - fees, 2)
    account.day_trades += 1
    position = {
        "id": item["id"],
        "symbol": item["symbol"],
        "qty": qty,
        "opened_at": item["time"],
        "entry": price,
        "entry_fees": fees,
        "partial": False,
        "highest": price,
        "pending_exit": "",
        **plan,
    }
    _price_position(position, item["quote"])
    account.positions.insert(0, position)
    item["position_id"] = position["id"]
    account.blocked.add(item["symbol"])


def _apply_sell(account: Account, position: dict, item: dict, risk: RiskConfig) -> None:
    qty, price, fees = item["filled"], item["price"], item["fees"]
    account.cash = round(account.cash + qty * price - fees, 2)
    entry_fees = round(position["entry_fees"] * qty / position["qty"], 2)
    pnl = round(qty * (price - position["entry"]) - fees - entry_fees, 2)
    position["entry_fees"] = round(position["entry_fees"] - entry_fees, 2)
    position["qty"] -= qty
    item["position_id"] = position["id"]
    account.realized = round(account.realized + pnl, 2)
    account.trades.insert(
        0,
        {
            "id": f"T{len(account.trades) + 1:05d}",
            "position_id": position["id"],
            "time": item["time"],
            "opened_at": position["opened_at"],
            "symbol": item["symbol"],
            "entry": position["entry"],
            "exit": price,
            "qty": qty,
            "pnl": pnl,
            "fees": round(fees + entry_fees, 2),
            "reason": item["reason"],
            "closed": position["qty"] == 0,
            "notes": "",
        },
    )
    if position["qty"]:
        _price_position(position, item["quote"])
    else:
        account.positions.remove(position)
        account.blocked.add(item["symbol"])
    if pnl < 0 and risk.cooldown_minutes:
        account.cooldown_until = _after(item["time"], risk.cooldown_minutes)


def order(
    account: Account,
    symbol: str,
    side: Literal["BUY", "SELL"],
    qty: int | None,
    bar: dict,
    setup: dict,
    risk: RiskConfig,
    *,
    limit: float | None = None,
    client_id: str | None = None,
    source: str = "Manual",
    reason: str = "Manual",
) -> dict:
    """Submit a paper IOC order. Business rejections are retained in the journal.

    Retries with the same client_id return the original result without a second
    fill. Sells may only reduce an existing position, including during a halt.
    """
    if side not in ("BUY", "SELL") or not symbol:
        raise ValueError("Invalid side or symbol")
    if qty is not None and (type(qty) is not int or qty <= 0):
        raise ValueError("Expected a positive whole-share quantity")
    if limit is not None and (not math.isfinite(limit) or limit <= 0):
        raise ValueError("Expected a positive limit price")
    if client_id:
        prior = next((o for o in account.orders if o["client_id"] == client_id), None)
        if prior:
            if (prior["symbol"], prior["side"], prior["requested"], prior["limit"]) != (
                symbol,
                side,
                qty,
                limit,
            ):
                raise ValueError("Order id already used with different parameters")
            return prior
    time, quote, spread = bar["time"], bar["close"], bar.get("spread", 0.0)
    if not math.isfinite(quote) or quote <= 0 or not 0 <= spread < 100:
        raise ValueError("Invalid price or spread")
    if time < account.last_bars.get(symbol, ""):
        raise ValueError("Quote predates the latest market observation")
    _session(account, time)
    position = _position(account, symbol)
    if position:
        _price_position(position, quote)
    _loss_guard(account, time, risk)
    execution = _execution_price(quote, spread, side, risk)
    item = {
        "id": f"O{len(account.orders) + 1:05d}",
        "client_id": client_id,
        "time": time,
        "symbol": symbol,
        "side": side,
        "assumptions": risk.model_dump(),
        "requested": qty,
        "qty": qty or 0,
        "quote": quote,
        "limit": limit,
        "filled": 0,
        "price": 0.0,
        "fees": 0.0,
        "status": "Rejected",
        "reason": reason,
        "source": source,
        "position_id": None,
    }
    try:
        if side == "BUY":
            qty, plan = _buy_checks(
                account, symbol, time, execution, quote, spread, setup, risk, qty
            )
        else:
            if not position or (qty or 0) > position["qty"]:
                raise ValueError("Insufficient shares for sale")
            qty = qty or position["qty"]
        item["qty"] = qty
    except ValueError as exc:
        item["reason"] = str(exc)
    else:
        bucket = bar.get("bar_time", time)
        last, used = account.consumed.get(symbol, ("", 0))
        used = used if last == bucket else 0
        available = (
            int(max(bar.get("volume", 0), 0) * risk.participation_pct / 100) - used
        )
        if limit is not None and (
            execution > limit if side == "BUY" else execution < limit
        ):
            item.update(status="Unfilled", reason="Limit price not met")
        elif available <= 0:
            item.update(status="Unfilled", reason="No available volume")
        else:
            filled = min(qty, available)
            fees = _cost(execution, filled, risk, side)
            item.update(
                filled=filled,
                price=execution,
                fees=fees,
                status="Partial" if filled < qty else "Filled",
            )
            if side == "BUY":
                _apply_buy(account, item, plan)
            else:
                _apply_sell(account, position, item, risk)
            account.consumed[symbol] = (bucket, used + filled)
            account.fees = round(account.fees + fees, 2)
    account.orders.insert(0, item)
    if item["filled"]:
        message = f"{side} {item['filled']} {symbol} at ₹{execution:,.2f} · {reason}"
        kind = {
            "Stop-loss": "stop",
            "Target": "target",
            "Partial profit": "target",
        }.get(reason, side.lower())
    else:
        message = f"{side} {symbol} · {item['status']} · {item['reason']}"
        kind = "order"
    _event(account, time, kind, message, symbol)
    _loss_guard(account, time, risk)
    if source == "Manual":
        mark_equity(account, time)
    return item


def _manage_position(
    account: Account, position: dict, tick: dict, risk: RiskConfig
) -> None:
    """Track a long at observed prints. A stop becomes a market sale, not a floor."""
    symbol, price = position["symbol"], tick["close"]

    def sell(reason: str, qty: int | None = None, quote: float = price) -> int:
        return order(
            account,
            symbol,
            "SELL",
            qty,
            {**tick, "close": quote},
            {},
            risk,
            source="Protection",
            reason=reason,
        )["filled"]

    if position["pending_exit"]:
        sell(position["pending_exit"])
        return
    if price <= position["stop"]:
        position["pending_exit"] = "Stop-loss"
        sell("Stop-loss")
        return

    entry = position["entry"]
    partial_price = entry * (1 + risk.partial_at_pct / 100)
    if (
        not position["partial"]
        and risk.partial_at_pct
        and risk.partial_sell_pct
        and price >= partial_price
        and partial_price < position["target"]
    ):
        qty = int(position["qty"] * risk.partial_sell_pct / 100)
        if qty and sell(
            "Partial profit", qty, min(price, max(partial_price, tick["open"]))
        ):
            position["partial"] = True
            if not position["qty"]:
                return
    if price >= position["target"]:
        position["pending_exit"] = "Target"
        sell("Target", quote=min(price, max(position["target"], tick["open"])))
        return
    position["highest"] = max(position["highest"], price)
    if risk.breakeven_at_pct and position["highest"] >= entry * (
        1 + risk.breakeven_at_pct / 100
    ):
        position["stop"] = max(position["stop"], entry)
    if risk.trailing_pct:
        trailing = round(position["highest"] * (1 - risk.trailing_pct / 100), 2)
        position["stop"] = max(position["stop"], trailing)
    _price_position(position, price)


def _observe_signals(account: Account, ticks: dict[str, dict], time: str) -> None:
    for signal in account.signals:
        if signal["time"][:10] != account.day:
            break
        if signal["status"] == "Active" and _as_clock(time) >= signal["expires"]:
            signal["status"] = "Expired"
        symbol = signal["symbol"]
        if (
            symbol in ticks
            and signal["status"] in ("Active", "Filled")
            and ticks[symbol]["close"] < signal["pivot"]
        ):
            signal["status"] = "Failed"
            _event(
                account,
                time,
                "false_breakout",
                f"{symbol} fell back below the pivot",
                symbol,
            )


def _signal(
    account: Account,
    symbol: str,
    tick: dict,
    setup: dict,
    risk: RiskConfig,
    entry: EntryConfig,
    closed: bool,
    auto: bool,
    route=None,
) -> None:
    if symbol in account.signaled:
        return
    decision = evaluate(
        setup, tick, entry, session_open=account.session_opens[symbol], closed=closed
    )
    if not decision["triggered"]:
        return
    time = tick["time"]
    account.signaled.add(symbol)
    signal = {
        "id": f"S{len(account.signals) + 1:05d}",
        "time": time,
        "symbol": symbol,
        "entry": decision["entry"],
        "pivot": setup["pivot"],
        "rvol": tick.get("rvol", 0),
        "mode": entry.mode,
        "status": "Active",
        "reason": decision["reason"],
        "expires": _after(time, entry.expiry_minutes),
    }
    account.signals.insert(0, signal)
    _event(
        account,
        time,
        "breakout",
        f"{symbol} breakout at ₹{decision['entry']:,.2f}",
        symbol,
    )
    if route:
        item = route(signal, tick, setup, auto, decision["limit"])
        if item:
            signal.update(
                status="Filled" if item["filled"] else "Rejected",
                reason=item["reason"],
                order_id=item["id"],
            )
        return
    if auto:
        item = order(
            account,
            symbol,
            "BUY",
            None,
            {**tick, "close": decision["entry"]},
            setup,
            risk,
            limit=decision["limit"],
            source="Strategy",
            reason=decision["reason"],
        )
        signal["status"] = "Filled" if item["filled"] else "Rejected"
        signal["reason"] = item["reason"]
        signal["order_id"] = item["id"]


def _ticks(bar: dict) -> list[dict]:
    """Expand a synthetic candle into successive observations.

    A synthetic bar specifies its path. For ambiguous OHLC data take the low
    before the high (conservative for existing longs). Allocate the volume
    evenly over four prints at the same relative-volume multiple. No tick
    includes a high, low, or accumulated volume from later in its sequence.
    """
    prices = {"O": bar["open"], "L": bar["low"], "H": bar["high"], "C": bar["close"]}
    path = "OHLC" if bar.get("path") == "OHLC" else "OLHC"
    observed = []
    result = []
    for index, key in enumerate(path):
        observed.append(prices[key])
        time = bar["time"]
        if len(time) > 10 and index != 3:
            time = _after(time, (-5, -3, -2)[index])
        result.append(
            {
                "time": time,
                "bar_time": bar["time"],
                "open": bar["open"],
                "close": prices[key],
                "high": max(observed),
                "low": min(observed),
                "volume": int(bar.get("volume", 0) * (index + 1) / 4),
                "spread": bar.get("spread", 0),
                "rvol": bar.get("rvol", 0),
            }
        )
    return result


def process(
    account: Account,
    bars: dict[str, dict],
    setups: dict[str, dict],
    risk: RiskConfig,
    entry: EntryConfig,
    *,
    allowed: set[str] | None = None,
    route=None,
) -> None:
    """Consume one aligned, completed 5m interval (or daily demo seed bar).

    Mark all holdings before making any decisions. Exits take priority over
    entries at each print, then higher setup score and alphabetical symbol.
    `allowed` limits automated entries, never protection or notifications.
    """
    if not bars:
        return
    time = next(iter(bars.values()))["time"]
    if any(b["time"] != time for b in bars.values()):
        raise ValueError("Bars must share the same timestamp")
    _session(account, time)
    active = {p["symbol"] for p in account.positions} | account.signaled
    candidates = set()
    streams = {}
    for symbol, bar in bars.items():
        if time <= account.last_bars.get(symbol, ""):
            continue
        account.session_opens.setdefault(symbol, bar.get("session_open", bar["open"]))
        if setups.get(symbol, {}).get("status") in ("Valid VCP", "Near breakout"):
            candidates.add(symbol)
        if symbol in active or symbol in candidates:
            streams[symbol] = _ticks(bar)
    priority = sorted(candidates, key=lambda s: (-setups[s].get("score", 0), s))
    for index in range(4):
        ticks = {symbol: path[index] for symbol, path in streams.items()}
        now = next(iter(ticks.values()))["time"] if ticks else time
        _observe_signals(account, ticks, now)
        for position in account.positions:
            if tick := ticks.get(position["symbol"]):
                _price_position(position, tick["close"])
        _loss_guard(account, now, risk)
        for position in account.positions.copy():
            if tick := ticks.get(position["symbol"]):
                _manage_position(account, position, tick, risk)
        for symbol in priority:
            _signal(
                account,
                symbol,
                ticks[symbol],
                setups[symbol],
                risk,
                entry,
                index == 3,
                account.auto and (allowed is None or symbol in allowed),
                route,
            )
        for position in account.positions:
            if tick := ticks.get(position["symbol"]):
                _price_position(position, tick["close"])
        _loss_guard(account, now, risk)
    for symbol in bars:
        account.last_bars[symbol] = max(time, account.last_bars.get(symbol, ""))
    if not account.equity_curve or account.equity_curve[-1]["time"] <= time:
        mark_equity(account, time)
