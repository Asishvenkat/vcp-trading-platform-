"""Catalog-backed research. Never consult the demo tape."""

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select

from . import brokers, catalog
from .db import Experiment
from .ingest import Interval, ticker
from .intelligence import audit, clock, rate, transaction

router = APIRouter(prefix="/lab", dependencies=[Depends(rate)])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Window(Strict):
    symbols: list[str] = Field(min_length=1, max_length=40)
    start: date
    end: date
    interval: Interval = "1d"

    @field_validator("symbols")
    @classmethod
    def normalize(cls, values):
        return list(dict.fromkeys(map(ticker, values)))

    @model_validator(mode="after")
    def dates(self):
        if self.start > self.end or self.end > clock().date():
            raise ValueError("Choose an ordered historical range")
        return self


def save(state, kind, body):
    with transaction(state) as (db, h, _):
        row = Experiment(owner=h.owner, kind=kind, stamp=clock().isoformat(), body=body)
        db.add(row)
        db.flush()
        audit(h.data, f"{kind} #{row.id}")
        return row.id


@router.get("/history")
def history(request: Request, offset: int = 0):
    with transaction(request.app.state, readonly=True) as (db, h, _):
        return [
            dict(r._mapping)
            for r in db.execute(
                select(Experiment.id, Experiment.kind, Experiment.stamp)
                .where(Experiment.owner == h.owner)
                .order_by(Experiment.id.desc())
                .offset(max(0, offset))
                .limit(30)
            )
        ]


@router.get("/history/{rid}")
def result(request: Request, rid: int):
    with transaction(request.app.state, readonly=True) as (db, h, _):
        row = db.get(Experiment, rid)
        if not row or row.owner != h.owner:
            raise HTTPException(404, "Unknown study")
        return row.body


@router.post("/sync")
def sync(request: Request, data: Window):
    broker = brokers.FyersBroker(request.app.state.settings)
    lines = ["symbol,time,open,high,low,close,volume"]
    for symbol in data.symbols:
        bars = broker.history(
            symbol,
            str(data.start),
            str(data.end),
            "D" if data.interval == "1d" else "5",
        )
        if not bars:
            raise ValueError("No FYERS history for " + symbol)
        lines.extend(
            symbol
            + ","
            + ",".join(
                str(b[k]) for k in ("time", "open", "high", "low", "close", "volume")
            )
            for b in bars
        )
    summary = catalog._upload(request, "\n".join(lines).encode(), data.interval)
    return {
        "id": save(request.app.state, "FYERS", data.model_dump(mode="json") | summary),
        **summary,
    }


class Profile(Strict):
    symbol: str
    industry: str = Field(max_length=100)
    cap_cr: float = Field(gt=0)
    as_of: date


@router.post("/profile")
def profile(request: Request, data: Profile):
    with transaction(request.app.state) as (db, h, _):
        stock = catalog._instrument(db, data.symbol)
        h.data.setdefault("profiles", {}).setdefault(stock.symbol, {})[
            str(data.as_of)
        ] = data.model_dump(mode="json")
        audit(h.data, "Profile " + stock.symbol)


from typing import Literal
from uuid import uuid4

from . import analytics, engine
from .db import Instrument
from .intelligence import notify


class Ticket(Strict):
    symbol: str
    qty: int = Field(gt=0, le=10000000)
    limit: float | None = Field(None, gt=0)
    side: Literal["BUY", "SELL"] = "BUY"
    action: Literal["place", "modify", "cancel"] = "place"
    id: str = ""


@router.post("/ticket")
def ticket(request: Request, t: Ticket):
    with transaction(request.app.state) as (_, h, w):
        d = h.data
        pending = d.setdefault("tickets", {})
        key = uuid4().hex if t.action == "place" else t.id
        if t.action != "place" and pending.get(key, {}).get("status") != "Pending":
            raise ValueError("Not pending")
        if t.action == "cancel":
            pending[key]["status"] = "Cancelled"
        else:
            if t.side == "BUY" and (w.account.halted or d.get("halt")):
                raise ValueError("Simulation halted")
            pending[key] = {
                **t.model_dump(),
                "symbol": ticker(t.symbol),
                "id": key,
                "status": "Pending",
                "created": clock().isoformat(),
            }
        audit(d, str(pending[key]))
        return pending[key]


def settle(state):
    from .calendar_nse import is_open
    from .recommendations import snapshot

    now = clock()
    if not is_open(now):
        return
    with transaction(state, readonly=True) as (_, h, _w):
        pending = [
            x for x in h.data.get("tickets", {}).values() if x["status"] == "Pending"
        ]
    for t in pending:
        quote = snapshot(state.settings, t["symbol"], None, False)
        if not quote:
            continue
        with transaction(state) as (db, h, w):
            d = h.data
            now = clock()
            risk = w.config.risk.model_copy(update={"execution_delay_ms": 0})
            stamp = datetime.fromisoformat(quote["time"])
            if (
                not is_open(now)
                or not 0 <= (now - stamp).total_seconds() <= 60
                or (stamp - datetime.fromisoformat(t["created"])).total_seconds()
                < risk.latency_seconds
                or d.get("tickets", {}).get(t["id"]) != t
                or (t["side"] == "BUY" and (w.account.halted or d.get("halt")))
            ):
                continue
            price = engine._execution_price(quote["price"], 0, t["side"], risk)
            if t["limit"] and (
                price > t["limit"] if t["side"] == "BUY" else price < t["limit"]
            ):
                continue
            a = ledger(d, risk)
            symbol = t["symbol"]
            if stock := db.get(Instrument, symbol):
                a.sectors[symbol] = stock.sector
            if t["side"] == "SELL":
                p = engine._position(a, symbol)
                if p and p.get("signal"):
                    from .db import Record
                    from .intelligence import records

                    row = db.scalar(records(db, h).where(Record.key == p["signal"]))
                else:
                    row = None
            item = engine.order(
                a,
                symbol,
                t["side"],
                t["qty"],
                {
                    "time": now.isoformat()[:19],
                    "close": quote["price"],
                    "volume": quote["volume"],
                    "bar_time": str(now.date()),
                },
                {},
                risk,
                limit=t["limit"],
                client_id=t["id"],
            )
            if item["filled"] and t["side"] == "SELL" and row:
                from .intelligence import exits

                exits(d, row, a.trades)
            d["tickets"][t["id"]].update(status=item["status"], result=item)
            d["account"] = a.model_dump(mode="json")
            audit(d, item["id"] + " " + item["status"])
            notify(
                d,
                ("Opened" if t["side"] == "BUY" else "Closed")
                if item["filled"]
                else "Risk",
                symbol + " " + item["reason"],
            )


def ledger(d, risk):
    return (
        engine.Account.model_validate(d["account"])
        if "account" in d
        else engine.new_account(risk)
    )


@router.get("/portfolio")
def portfolio(request: Request):
    with transaction(request.app.state, readonly=True) as (_, h, w):
        a = ledger(h.data, w.config.risk)
        return {
            "simulation": True,
            **breakdown(a),
            "tickets": list(h.data.get("tickets", {}).values()),
            "paused": h.data.get("halt", False),
            "summary": engine.summary(a, w.config.risk),
            "positions": a.positions,
            "orders": a.orders,
            "trades": a.trades,
            "reconciliation": engine.reconcile(a),
            "metrics": analytics.metrics(a, w.config.risk),
        }


@router.post("/control/{action}")
def control(request: Request, action: Literal["pause", "resume", "reset"]):
    with transaction(request.app.state) as (db, h, w):
        if action == "reset":
            if not h.data.get("halt"):
                raise ValueError("Pause before resetting")
            db.add(
                Experiment(
                    owner=h.owner,
                    kind="account",
                    stamp=clock().isoformat(),
                    body={k: h.data.pop(k, {}) for k in ("account", "tickets")},
                )
            )
            h.data["account"] = engine.new_account(w.config.risk).model_dump(
                mode="json"
            )
        else:
            h.data["halt"] = action == "pause"
        audit(h.data, "Paper " + action)


class ListEdit(Strict):
    name: str = Field(min_length=1, max_length=50)
    symbols: list[str] = Field(max_length=40)
    above: dict[str, float] = Field(default_factory=dict)


@router.post("/lists")
def lists(request: Request, q: ListEdit):
    from .db import Candle
    from .studies import features

    with transaction(request.app.state) as (db, h, _):
        d = h.data
        symbols = list(dict.fromkeys(map(ticker, q.symbols)))
        d.setdefault("lists", {})[q.name] = symbols
        d.setdefault("thresholds", {})[q.name] = {
            s: p for s, p in q.above.items() if s in symbols
        }
        rows = []
        for s in symbols:
            bars = list(
                db.scalars(
                    select(Candle)
                    .where(Candle.symbol == s, Candle.resolution == "1d")
                    .order_by(Candle.stamp.desc())
                    .limit(60)
                )
            )
            last = (
                features([{"time": b.stamp, **b.data} for b in reversed(bars)])[-1]
                if bars
                else {}
            )
            rows.append({"symbol": s, "above": q.above.get(s), **last})
        audit(d, "Watchlist " + q.name)
        return {"rows": rows, "dataset": "Historical catalog"}


def watch_prices(state):
    from .calendar_nse import is_open
    from .recommendations import snapshot

    if not is_open(clock()):
        return
    with transaction(state) as (_, h, _w):
        thresholds = h.data.get("thresholds", {})
    for name, items in thresholds.items():
        for symbol, above in items.items():
            m = snapshot(state.settings, symbol, None, False)
            now = clock()
            if (
                not m
                or not 0
                <= (now - datetime.fromisoformat(m["time"])).total_seconds()
                <= 60
            ):
                continue
            with transaction(state) as (_, h, _w):
                seen = h.data.setdefault("crossed", {})
                key = f"{name}/{symbol}"
                if m["price"] >= above and not seen.get(key):
                    notify(h.data, "Watchlist", f"{name} {symbol} ≥ ₹{above}")
                seen[key] = m["price"] >= above


def breakdown(a):
    from collections import defaultdict

    periods = {k: {} for k in ("day", "week", "month", "year")}
    last = a.capital
    for p in a.equity_curve:
        day = date.fromisoformat(p["time"][:10])
        for bucket, key in zip(
            periods.values(),
            (str(day), day.strftime("%G-W%V"), str(day)[:7], str(day.year)),
        ):
            bucket[key] = round(bucket.get(key, 0) + p["equity"] - last, 2)
        last = p["equity"]
    by_id = {o["id"]: o["source"] for o in a.orders}
    pnl = defaultdict(float)
    allocations = {k: defaultdict(float) for k in ("source", "sector", "stock")}
    for p in a.positions:
        for key, item in zip(
            allocations,
            (by_id[p["id"]], a.sectors.get(p["symbol"], "Unclassified"), p["symbol"]),
        ):
            allocations[key][item] += p["qty"] * p["price"]
    for t in a.trades:
        pnl[by_id[t["position_id"]]] += t["pnl"]
    return {
        "period_pnl": periods,
        "allocation": allocations,
        "attribution": pnl,
        "largest_weight_pct": 100
        * max(allocations["stock"].values(), default=0)
        / max(0.01, engine._equity(a)),
        "best": max(a.trades, key=lambda t: t["pnl"], default=None),
        "worst": min(a.trades, key=lambda t: t["pnl"], default=None),
    }


@router.post("/master")
def master(request: Request):
    """Refresh NSE equity names without overwriting operator sector metadata."""
    import csv

    import httpx

    try:
        response = httpx.get(
            "https://public.fyers.in/sym_details/NSE_CM.csv",
            timeout=15,
            follow_redirects=False,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ValueError("FYERS master unavailable") from exc
    equities = {}
    for row in csv.reader(response.text.splitlines()):
        if (
            len(row) > 9
            and row[9].startswith("NSE:")
            and row[9].endswith("-EQ")
            and row[1].strip()
        ):
            equities[ticker(row[9])] = row[1].strip()[:160]
    if not equities:
        raise ValueError("Unrecognized master format")
    with transaction(request.app.state) as (db, h, _):
        stocks = {stock.symbol: stock for stock in db.scalars(select(Instrument))}
        for symbol, name in equities.items():
            if symbol in stocks:
                stocks[symbol].name = name
            else:
                db.add(Instrument(symbol=symbol, name=name, sector="Unclassified"))
        audit(h.data, "Master updated")
    return {"equities": len(equities)}
