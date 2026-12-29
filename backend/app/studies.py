"""Deterministic prefix research on operator-supplied historical candles."""

import itertools
from datetime import datetime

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


class Study(Window):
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
    return times, result, sectors


def simulate(times, data, sectors, q, risk, strategy):
    a = engine.new_account(risk)
    a.sectors = sectors
    previous = {}
    signals = []
    for now in times:
        engine._session(a, now)
        for s in q.symbols:
            b = data[now].get(s)
            if not b:
                continue
            prev = previous.get(s)
            if prev:
                side = prev["signal"]
                p = engine._position(a, s)
                bar = {**b, "volume": prev["volume"], "close": b["open"]}
                if side and (side == "BUY") != (p is not None):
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
                if p := engine._position(a, s):
                    for price in [b["open"], b["low"], b["high"], b["close"]]:
                        if not p["qty"]:
                            break
                        engine._manage_position(a, p, {**bar, "close": price}, risk)
            action = "BUY" if b["close"] > b["open"] else "SELL"
            previous[s] = {**b, "signal": action}
            signals.append({"symbol": s, "time": now, "signal": action})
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
    times, data, sectors = dataset(state, q, cfg.scanner)
    if q.split and not times[0][:10] < q.split <= times[-1][:10]:
        raise ValueError("Split must be inside study")
    runs = []
    for strategy in q.strategies:
        if strategy != "Momentum":
            raise ValueError("Unknown strategy")
        for slip in q.slippage or [cfg.risk.slippage_bps]:
            if not 0 <= slip <= 500:
                raise ValueError("Slippage in basis points")
            risk = cfg.risk.model_copy(
                update={"capital": q.capital, "slippage_bps": slip}
            )
            run = simulate(times, data, sectors, q, risk, strategy)
            cuts = [0, len(times)]
            if q.split:
                cuts.insert(
                    1, next(i for i, t in enumerate(times) if t[:10] >= q.split)
                )
            run["windows"] = (
                [
                    {
                        "start": times[i],
                        "end": times[j - 1],
                        "metrics": simulate(
                            times[i:j], data, sectors, q, risk, strategy
                        )["metrics"],
                    }
                    for i, j in itertools.pairwise(cuts)
                ]
                if q.split
                else []
            )
            runs.append(run)
    prices = [data[t][q.benchmark]["close"] for t in times if q.benchmark in data[t]]
    body = {
        "dataset": "Historical catalog · simulated fills",
        "as_of": times[-1],
        "query": q.model_dump(mode="json"),
        "benchmark_pct": 100 * (prices[-1] / prices[0] - 1) if prices else None,
        "runs": runs,
        "bars": [dict(b, symbol=s) for t in times for s, b in data[t].items()],
    }
    return {"id": save(state, "Replay" if q.cursor else "Backtest", body), **body}
