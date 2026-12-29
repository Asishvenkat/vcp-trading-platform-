"""Deterministic prefix research on operator-supplied historical candles."""

import itertools
from datetime import date, datetime

import pandas as pd
from fastapi import Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import analytics, catalog, engine, scanner
from .db import Candle
from .intelligence import transaction
from .lab import Window, router, save


def features(bars):
    x = pd.DataFrame(bars)
    c = x.close
    x["sma"] = c.rolling(20).mean()
    x["ma50"] = c.rolling(50).mean()
    x["upper"] = x.sma + 2 * c.rolling(20).std()
    x["lower"] = x.sma - 2 * c.rolling(20).std()
    x["macd"] = (
        c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    )
    diff = c.diff()
    x["rsi"] = 100 * diff.clip(lower=0).rolling(14).sum() / diff.abs().rolling(14).sum()
    x["atr"] = (
        (
            pd.concat([x.high, c.shift()], axis=1).max(axis=1)
            - pd.concat([x.low, c.shift()], axis=1).min(axis=1)
        )
        .rolling(14)
        .mean()
    )
    u = x.high.diff()
    d = -x.low.diff()
    plus = u.where((u > d) & (u > 0), 0).rolling(14).sum()
    minus = d.where((d > u) & (d > 0), 0).rolling(14).sum()
    x["adx"] = (100 * (plus - minus).abs() / (plus + minus)).rolling(14).mean()
    x["turnover"] = x.volume * c / 1e7
    x["change"] = 100 * c.pct_change()
    return x.astype(object).where(x.notna(), None).to_dict("records")


from .builder import evaluate


class Study(Window):
    folds: int = Field(1, ge=1, le=12)
    cursor: int | None = Field(None, ge=1, le=5000)
    strategies: list[str] = Field(default=["Momentum"], min_length=1, max_length=5)
    capital: float = Field(1000000, ge=1000, le=1e9)
    benchmark: str = ""
    split: str = ""
    slippage: list[float] = Field(default=[], max_length=4)


def dataset(state, q, cfg):
    symbols = list(dict.fromkeys(q.symbols + ([q.benchmark] if q.benchmark else [])))
    bars = {}
    sectors = {}
    with Session(state.store.engine) as db:
        for symbol in symbols:
            stock = catalog._instrument(db, symbol)
            sectors[symbol] = stock.sector
            query = (
                select(Candle)
                .where(
                    Candle.symbol == symbol,
                    Candle.resolution == q.interval,
                    Candle.stamp >= str(q.start),
                    Candle.stamp <= str(q.end) + "T23:59",
                )
                .order_by(Candle.stamp)
                .limit(q.cursor or 5001)
            )
            series = [{"time": r.stamp, **r.data} for r in db.scalars(query)]
            if not series or len(series) > 5000:
                raise ValueError("Choose 1–5000 stored bars per symbol")
            if any(
                str(q.start) < day <= series[-1]["time"][:10] for day in stock.actions
            ):
                raise ValueError("Split study at registered corporate action")
            bars[symbol] = series
    if (
        sum(map(len, bars.values())) * len(q.strategies) * max(1, len(q.slippage))
        > 50000
    ):
        raise ValueError(
            "Reduce dates or universe to 50,000 instrument-bars across runs"
        )
    times = sorted({b["time"] for rows in bars.values() for b in rows})[: q.cursor]
    bars = {s: [b for b in rows if b["time"] <= times[-1]] for s, rows in bars.items()}
    ranks = {
        stamp: {r["symbol"]: r for r in rows}
        for stamp, rows in scanner.timeline(bars, cfg)
    }
    result = {}
    for s, series in bars.items():
        if not series:
            continue
        for b in features(series):
            stamp = b["time"]
            setup = ranks[stamp][s]
            result.setdefault(stamp, {})[s] = {
                **b,
                "vcp": int(setup["status"] in ("Valid VCP", "Near breakout")),
                "rs": setup["rs"],
                "pivot": setup["pivot"],
                "sector": sectors[s],
            }
    with transaction(state) as (_, hub, _w):
        profiles = hub.data.get("profiles", {})
    for symbol, series in bars.items():
        if not series:
            continue
        periods = {}
        keys = {}
        for b in series:
            day = date.fromisoformat(b["time"][:10])
            key = day if q.interval == "5m" else day.isocalendar()[:2]
            keys[b["time"]] = key
            if key not in periods:
                periods[key] = b.copy()
            else:
                current = periods[key]
                current.update(
                    high=max(current["high"], b["high"]),
                    low=min(current["low"], b["low"]),
                    close=b["close"],
                    volume=current["volume"] + b["volume"],
                )
        prior = dict(zip(periods, [{}] + features(list(periods.values()))[:-1]))
        for stamp, key in keys.items():
            row = result[stamp][symbol]
            row["higher"] = prior[key]
            eligible = [t for t in profiles.get(symbol, {}) if t <= stamp[:10]]
            if eligible:
                row.update(profiles[symbol][max(eligible)])
    return times, result, sectors


def simulate(times, data, sectors, q, risk, strategy, definition):
    a = engine.new_account(risk)
    a.sectors = sectors
    previous = {}
    signals = []
    for now in times:
        engine._session(a, now)
        current = {s: data[now][s] for s in q.symbols if s in data[now]}
        # Synchronize the whole portfolio before any allocation at this open.
        for p in a.positions:
            if p["symbol"] in current:
                engine._price_position(p, current[p["symbol"]]["open"])
        for side in ("SELL", "BUY"):
            for s, b in current.items():
                prev = previous.get(s)
                if not prev or prev["signal"] != side:
                    continue
                p = engine._position(a, s)
                if (side == "BUY") == bool(p):
                    continue
                bar = {"time": now, "volume": prev["volume"], "close": b["open"]}
                engine.order(
                    a,
                    s,
                    side,
                    None,
                    bar,
                    {"atr": prev.get("atr") or 0, "swing_low": prev["low"]},
                    risk,
                    source=strategy,
                )
        for field in ("open", "low", "high", "close"):
            for p in list(a.positions):
                s = p["symbol"]
                if s in current:
                    b = current[s]
                    engine._manage_position(
                        a,
                        p,
                        {
                            "time": now,
                            "open": b["open"],
                            "close": b[field],
                            "volume": previous[s]["volume"],
                        },
                        risk,
                    )
        for s, b in current.items():
            action, checks = (
                evaluate(definition, b)
                if definition
                else ("BUY" if b["close"] > b["open"] else "SELL", [])
            )
            if not action:
                previous[s] = {**b, "signal": ""}
                continue
            previous[s] = {**b, "signal": action}
            signals.append(
                {"checks": checks, "symbol": s, "time": now, "signal": action}
            )
        engine._loss_guard(a, now, risk)
        engine.mark_equity(a, now)
    m = analytics.metrics(a, risk)
    holding = [
        (
            datetime.fromisoformat(t["time"]) - datetime.fromisoformat(t["opened_at"])
        ).total_seconds()
        / 60
        for t in a.trades
        if t["closed"]
    ]
    return {
        "strategy": strategy,
        "risk": risk.model_dump(),
        "metrics": m
        | {"mean_minutes": sum(holding) / len(holding) if holding else None},
        "signals": signals,
        "orders": a.orders,
        "trades": a.trades,
        "positions": a.positions,
    }


@router.post("/study")
def study(request: Request, q: Study):
    state = request.app.state
    with transaction(state) as (_, _h, w):
        cfg = w.config
        definitions = _h.data.get("strategies", {})
    times, data, sectors = dataset(state, q, cfg.scanner)
    if q.split and not times[0][:10] < q.split <= times[-1][:10]:
        raise ValueError("Split must be inside study")
    runs = []
    for strategy in q.strategies:
        definition = definitions.get(strategy)
        if strategy != "Momentum" and not (definition and definition["active"]):
            raise ValueError("Unknown strategy")
        for slip in q.slippage or [cfg.risk.slippage_bps]:
            if not 0 <= slip <= 500:
                raise ValueError("Slippage in basis points")
            risk = cfg.risk.model_copy(
                update={
                    "execution_delay_ms": 0,
                    "capital": q.capital,
                    "slippage_bps": slip,
                }
            )
            if definition:
                risk = risk.model_copy(
                    update={
                        "stop_mode": "fixed",
                        "stop_pct": definition["stop_pct"],
                        "target_pct": definition["target_pct"],
                    }
                )
            run = simulate(times, data, sectors, q, risk, strategy, definition)
            run["definition"] = definition
            cuts = [0, len(times)]
            if q.split:
                cuts.insert(
                    1, next(i for i, t in enumerate(times) if t[:10] >= q.split)
                )
            elif q.folds > 1:
                cuts = sorted({i * len(times) // q.folds for i in range(q.folds + 1)})
            run["windows"] = (
                [
                    {
                        "start": times[i],
                        "end": times[j - 1],
                        "metrics": simulate(
                            times[i:j], data, sectors, q, risk, strategy, definition
                        )["metrics"],
                    }
                    for i, j in itertools.pairwise(cuts)
                ]
                if len(cuts) > 2
                else []
            )
            runs.append(run)
    # Pick a trailing-window winner separately for each cost assumption.
    # Never choose a fee rate from later realized performance.
    forward = []
    for slip in sorted({r["risk"]["slippage_bps"] for r in runs}):
        candidates = [r for r in runs if r["risk"]["slippage_bps"] == slip]
        for i in range(1, len(candidates[0]["windows"])):
            selected = max(
                candidates,
                key=lambda x: x["windows"][i - 1]["metrics"]["total_return_pct"],
            )
            train, test = selected["windows"][i - 1 : i + 1]
            forward.append(
                {
                    "slippage": slip,
                    "strategy": selected["strategy"],
                    "trained_through": train["end"],
                    "test_from": test["start"],
                    "test_through": test["end"],
                    "test_return_pct": test["metrics"]["total_return_pct"],
                }
            )
    prices = [data[t][q.benchmark]["close"] for t in times if q.benchmark in data[t]]
    body = {
        "dataset": "Historical catalog · simulated fills",
        "as_of": times[-1],
        "query": q.model_dump(mode="json"),
        "benchmark_pct": 100 * (prices[-1] / prices[0] - 1) if prices else None,
        "runs": runs,
        "walk_forward": forward,
        "bars": [dict(b, symbol=s) for t in times for s, b in data[t].items()],
    }
    return {
        "id": save(state, "Replay" if q.cursor else "Backtest", body),
        "finished": bool(q.cursor and len(times) < q.cursor),
        **body,
    }


@router.post("/screen")
def screen(request: Request, q: Study):
    state = request.app.state
    with transaction(state) as (_, h, w):
        definitions = h.data.get("strategies", {})
    times, data, _ = dataset(state, q, w.config.scanner)
    rows = []
    for name in q.strategies:
        if name not in definitions:
            raise ValueError("Save a strategy first")
        for symbol in q.symbols:
            b = next(
                (data[t][symbol] for t in reversed(times) if symbol in data[t]), None
            )
            if b:
                action, checks = evaluate(definitions[name], b)
                rows.append(
                    {
                        **b,
                        "symbol": symbol,
                        "strategy": name,
                        "action": action or "Hold",
                        "checks": checks,
                    }
                )
    return {"id": save(state, "Screen", {"rows": rows}), "rows": rows}
