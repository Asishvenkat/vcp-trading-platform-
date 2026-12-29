"""One transaction per decision. Network calls run outside the desk lock."""

import time
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session
from sqlalchemy.orm.attributes import flag_modified

from . import auth, engine
from .calendar_nse import IST, is_open
from .db import Desk, Hub, Instrument, Record
from .desk import Workspace
from .recommendations import Rules, analyze, snapshot, validate

EVENTS = [
    "Research",
    "Watchlist",
    "Weekly",
    "Monthly",
    "Qualified",
    "Review",
    "Opened",
    "Closed",
    "Target",
    "Stop-loss",
    "Summary",
    "Disconnected",
    "Unavailable",
    "Risk",
    "Error",
]
Mode = Literal["Alert", "Paper", "Disabled", "Inherit"]


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Mode = "Alert"
    state: Literal["Enabled", "Paused", "Disabled", "Removed"] = "Enabled"
    rules: Rules = Field(default_factory=Rules)


def clock():
    return datetime.now(IST)


def load(db, settings):
    owner = auth.digest(
        ("operator:" if settings.password_hash else "demo:") + settings.operator_name
    )
    hub = db.get(Hub, owner, with_for_update=True)
    if not hub:
        hub = Hub(
            owner=owner,
            data={
                "connection": "Disconnected",
                "dialogs": {},
                "sources": {
                    "Global": {
                        "mode": "Alert",
                        "state": "Enabled",
                        "rules": Rules().model_dump(),
                    },
                    "Manual": {"mode": "Inherit", "state": "Enabled", "rules": {}},
                    "VCP": {
                        "mode": "Paper",
                        "state": "Enabled",
                        "rules": {"distance_pct": None, "reward_risk": None},
                    },
                },
                "seen": {},
                "messages": {},
                "events": EVENTS,
                "outbox": [],
                "audit": [],
                "run": uuid4().hex,
            },
        )
        db.add(hub)
        db.flush()
    return hub


@contextmanager
def transaction(state, *, readonly=False):
    if readonly:
        owner = auth.digest(
            ("operator:" if state.settings.password_hash else "demo:")
            + state.settings.operator_name
        )
        with Session(state.store.engine) as db:
            hub = db.get(Hub, owner)
            if hub:
                yield db, hub, Workspace.model_validate(db.get(Desk, 1).body)
                return
    with state.store.transaction() as db:
        desk = db.get(Desk, 1, with_for_update=True)
        hub = load(db, state.settings)
        yield db, hub, Workspace.model_validate(desk.body)
        flag_modified(hub, "data")


def records(db, h):
    return select(Record).where(Record.owner == h.owner).order_by(Record.id.desc())


def audit(d, message):
    d["audit"].insert(0, {"time": clock().isoformat(), "message": message})


def notify(d, event, text):
    if event in d["events"]:
        d["outbox"].insert(
            0,
            {
                "id": uuid4().hex,
                "event": event,
                "message": f"{event} · {text}",
                "time": clock().isoformat(),
                "attempts": 0,
                "read": False,
                "severity": "Warning"
                if event in ("Risk", "Unavailable", "Disconnected", "Error")
                else "Info",
                "next": 0,
                "status": "Pending",
            },
        )


def policy(d, source):
    g = d["sources"]["Global"]
    local = d["sources"][source]
    return (g["mode"] if local["mode"] == "Inherit" else local["mode"]), Rules(
        **(g["rules"] | local["rules"])
    )


def risk_limits(base, rules):
    updates = {
        k: min(getattr(base, k), v)
        for k, v in rules.model_dump(exclude_none=True).items()
        if k.startswith("max_") and hasattr(base, k)
    }
    if rules.stop_pct:
        updates.update(stop_mode="fixed", stop_pct=rules.stop_pct)
    return base.model_copy(update=updates)


def decide(
    db, h, w, key, source, r, m, now, *, tick=None, setup=None, limit=None, auto=True
):
    d = h.data
    mode, rules = policy(d, source)
    desk_signal = source == "VCP"
    fingerprint = str(
        (
            source,
            r["run"] if desk_signal else "",
            r["time"][:10],
            r["symbol"],
            r["direction"],
            r["entry"],
        )
    )
    duplicate = fingerprint in d["seen"]
    r.update(
        source=source,
        origin=d["dialogs"].get(source, source),
        mode=mode,
        processed=clock().isoformat(),
        outcome="No order",
        notes="",
        exits=[],
    )
    if mode == "Proposal":
        mode = r["mode"] = "Disabled"
    if not desk_signal:
        stamp = datetime.fromisoformat(r["time"])
        expiration = (
            stamp + timedelta(minutes=rules.age_minutes)
            if rules.age_minutes is not None
            else None
        )
        r["expires"] = expiration.isoformat() if expiration else None
        prior = d.setdefault("directions", {}).get(r["symbol"])
        if (
            prior
            and prior["side"] != r["direction"]
            and prior["until"] >= now.isoformat()
        ):
            r.update(review=True, conflict=prior["source"])
    if stock := db.get(Instrument, r["symbol"]):
        m = {**m, "name": stock.name} if m else {}
    profiles = d.get("profiles", {}).get(r["symbol"], {})
    eligible = [t for t in profiles if t <= str(now.date())]
    if eligible and m:
        m["cap"] = profiles[max(eligible)]["cap_cr"]
    validate(r, m, now, rules, duplicate)
    if r["status"] == "Qualified" and not desk_signal and mode != "Disabled":
        d["directions"][r["symbol"]] = {
            "source": source,
            "side": r["direction"],
            "until": r["expires"] or str(now.date()) + "T23:59:59",
        }
    r["rules"] = rules.model_dump(exclude_none=True)
    if r["status"] == "Qualified" and not desk_signal and mode != "Disabled":
        d.setdefault("observations", {})[key] = r["symbol"]
    if not r["review"]:
        d["seen"][fingerprint] = key
    if not m:
        notify(d, "Unavailable", r["symbol"])
    if r["status"] in ("Qualified", "Review") and mode != "Disabled":
        notify(d, r["status"], r["symbol"] + " · " + r["origin"])
    if r["status"] == "Qualified":
        r["outcome"] = {
            "Proposal": "Proposal only · live unavailable",
            "Alert": "Alert only",
            "Disabled": "Disabled",
            "Paper": "Paper paused",
        }[mode]
        if mode == "Paper" and auto:
            risk = risk_limits(w.config.risk, rules)
            if w.account.halted or (not desk_signal and d.get("halt")):
                r["outcome"] = "Emergency halt"
            elif r["direction"] != "BUY":
                r["outcome"] = "Long-only simulation"
            else:
                if desk_signal:
                    account = w.account
                else:
                    risk = risk.model_copy(update={"execution_delay_ms": 0})
                    account = (
                        engine.Account.model_validate(d["account"])
                        if "account" in d
                        else engine.new_account(risk)
                    )
                    if stock := db.get(Instrument, r["symbol"]):
                        account.sectors[r["symbol"]] = stock.sector
                    tick = {
                        "time": now.isoformat()[:19],
                        "close": m["price"],
                        "volume": m["volume"],
                        "bar_time": now.date().isoformat(),
                    }
                    fill = engine._execution_price(m["price"], 0, "BUY", risk)
                    stop = rules.stop_pct or 100 * (1 - r["stop"] / fill)
                    target = 100 * (r["targets"][0] / fill - 1)
                    if rules.reward_risk and target < rules.reward_risk * stop:
                        r["outcome"] = "Paper reward/risk after slippage below minimum"
                        account = None
                    elif not 0.1 <= stop <= 50 or not 0.1 <= target <= 500:
                        r["outcome"] = "Outside paper level limits"
                        account = None
                    else:
                        risk = risk.model_copy(
                            update={
                                "stop_mode": "fixed",
                                "stop_pct": stop,
                                "target_pct": target,
                                "partial_at_pct": 0,
                                "breakeven_at_pct": 0,
                                "trailing_pct": 0,
                            }
                        )
                if account:
                    item = engine.order(
                        account,
                        r["symbol"],
                        "BUY",
                        None,
                        tick,
                        setup or {},
                        risk,
                        limit=limit,
                        source="Strategy" if desk_signal else source,
                        reason=r["original"][:120] if desk_signal else "Signal",
                    )
                    r.update(
                        order=item,
                        outcome="Paper opened" if item["filled"] else item["reason"],
                    )
                    if item["status"] == "Pending":
                        r["outcome"] = "Paper pending"
                    if item["filled"]:
                        position = account.positions[0]
                        r["plan"] = position.copy()
                        if not desk_signal:
                            position["signal"] = key
                        notify(d, "Opened", r["symbol"])
                    if not desk_signal:
                        engine.mark_equity(account, tick["time"])
                        d["account"] = account.model_dump(mode="json")
            if r["outcome"] not in ("Paper opened", "Paper pending"):
                notify(d, "Risk", r["outcome"])
    db.add(Record(owner=h.owner, key=key, source=source, data=r))
    audit(d, key + " · " + r["status"] + " · " + r["outcome"])
    return r.get("order")


def ingest(state, source, mid, text, stamp, edited=False):
    key = f"{source}:{mid}"
    with transaction(state) as (db, h, w):
        d = h.data
        if d["sources"].get(source, {}).get("state") != "Enabled":
            return
        if d["messages"].get(key, {}).get("text") == text or d["messages"].get(
            key, {}
        ).get("deleted"):
            return
        cfg = w.config.scanner
        if source != "Manual" and stamp.isoformat() < d["sources"][source].get(
            "since", ""
        ):
            return
    rows = analyze(text, state.settings)[:12]
    quotes = {s: snapshot(state.settings, s, cfg) for s in {r["symbol"] for r in rows}}
    with transaction(state) as (db, h, w):
        d = h.data
        old = d["messages"].get(key, {})
        if (
            (
                source != "Manual"
                and stamp.isoformat() < d["sources"].get(source, {}).get("since", "")
            )
            or old.get("text") == text
            or old.get("deleted")
            or d["sources"].get(source, {}).get("state") != "Enabled"
        ):
            return
        version = old.get("version", 0) + 1
        d["messages"][key] = {
            "text": text,
            "time": stamp.isoformat(),
            "version": version,
            "source": source,
            "count": len(rows),
        }
        audit(d, "Received " + key)
        for i, r in enumerate(rows):
            r.update(
                original=text,
                time=stamp.isoformat(),
                message=key,
                edited=bool(old or edited),
                review=bool(old or edited or r["review"]),
            )
            decide(
                db,
                h,
                w,
                f"{key}:{version}:{i}",
                source,
                r,
                quotes[r["symbol"]],
                clock(),
            )


def exits(d, row, trades):
    for t in reversed(trades):
        if t["position_id"] == row.data["order"]["id"] and not any(
            x["id"] == t["id"] for x in row.data["exits"]
        ):
            row.data["exits"].append(t)
            flag_modified(row, "data")
            notify(
                d,
                t["reason"] if t["reason"] in EVENTS else "Closed",
                t["symbol"] + " ₹" + str(t["pnl"]),
            )
            if t["closed"] and t["reason"] in EVENTS:
                notify(d, "Closed", t["symbol"])


@contextmanager
def replay(desk, w, settings):
    db = object_session(desk)
    h = load(db, settings)
    d = h.data
    # Only the demo clock inherits the pre-feed journal namespace.
    runs = d.setdefault("feed_runs", {})

    def run_id():
        if w.mode == "demo":
            return d["run"]
        key = "live" if w.mode == "live" else w.feed_id
        if key not in runs:
            runs[key] = uuid4().hex
        return runs[key]

    def reset_run():
        if w.mode == "demo":
            d["run"] = uuid4().hex
        else:
            runs[w.feed_id] = uuid4().hex

    account = w.account
    pending = {v["id"] for v in account.pending.values() if v["source"] == "Strategy"}
    mode, rules = policy(d, "VCP")
    if mode != "Paper" or d["sources"]["VCP"]["state"] != "Enabled":
        for symbol, request in list(account.pending.items()):
            if request["source"] == "Strategy":
                engine._cancel(account, symbol, w.now, "VCP execution disabled")
    previous = len(account.trades)

    def route(signal, tick, setup, auto, limit):
        nonlocal account, previous
        if account is not w.account:
            reset_run()
            account = w.account
            previous = len(account.trades)
        if d["sources"]["VCP"]["state"] != "Enabled":
            return None
        now = datetime.fromisoformat(signal["time"]).replace(tzinfo=IST)
        p = signal["entry"]
        risk = risk_limits(w.config.risk, policy(d, "VCP")[1])
        try:
            plan = engine.levels(p, setup, risk)
        except ValueError:
            plan = {"target": 0, "stop": 0}
        r = {
            "symbol": signal["symbol"],
            "entry": [p, p],
            "targets": [plan["target"]],
            "stop": plan["stop"],
            "direction": "BUY",
            "confidence": 100,
            "category": "INTRADAY",
            "time": now.isoformat(),
            "original": signal["reason"],
            "review": False,
            "run": run_id(),
        }
        m = {
            "price": tick["close"] if tick.get("tick") else p,
            "provider": {
                "demo": "Synthetic replay",
                "replay": "FYERS history",
                "live": "FYERS",
            }[w.mode],
            "time": now.isoformat(),
            "volume": tick["volume"],
            "vcp": True,
            "breakout": True,
            "ma50": setup.get("ma50"),
            "uptrend": setup.get("uptrend", 0) > 0,
            "rvol": signal["rvol"],
        }
        item = decide(
            db,
            h,
            w,
            run_id() + signal["id"],
            "VCP",
            r,
            m,
            now,
            tick=tick if tick.get("tick") else {**tick, "close": p},
            setup=setup,
            auto=auto,
            limit=limit,
        )

        if item and item["status"] == "Pending":
            pending.add(item["id"])
            account.pending[item["symbol"]]["stop_override"] = rules.stop_pct
        return item

    w._route = route
    yield
    if account is not w.account:
        reset_run()
    elif pending or len(account.trades) > previous:
        settled = {
            o["id"]: o
            for o in account.orders
            if o["id"] in pending and o["status"] != "Pending"
        }
        for row in db.scalars(
            records(db, h).where(
                Record.source == "VCP", Record.key.startswith(run_id())
            )
        ):
            if row.data.get("order"):
                if item := settled.get(row.data["order"]["id"]):
                    row.data.update(
                        order=item,
                        outcome="Paper opened" if item["filled"] else item["reason"],
                    )
                    flag_modified(row, "data")
                    notify(
                        d,
                        "Opened" if item["filled"] else "Risk",
                        item["symbol"] + " " + item["status"],
                    )
                    audit(d, row.key + " · " + item["status"])
                exits(d, row, account.trades[: len(account.trades) - previous])

    flag_modified(h, "data")


def mark(state):
    now = clock()
    with transaction(state) as (db, h, w):
        d = h.data
        if now.strftime("%H:%M") >= d.get("preferences", {}).get(
            "summary_time", "16:00"
        ) and d.get("summary") != str(now.date()):
            d["summary"] = str(now.date())
            from .lab import breakdown, ledger

            periods = breakdown(ledger(d, w.config.risk))["period_pnl"]
            for label, period, pattern in [
                ("Weekly", "week", "%G-W%V"),
                ("Monthly", "month", "%Y-%m"),
            ]:
                current = now.strftime(pattern)
                previous = d.get(label)
                if previous and previous != current:
                    notify(
                        d,
                        label,
                        f"{previous} simulated ₹{periods[period].get(previous, 0)}",
                    )
                d[label] = current
            trades = [
                t
                for t in d.get("account", {}).get("trades", [])
                if t["time"][:10] == d["summary"]
            ]
            notify(
                d,
                "Summary",
                f"FYERS paper · {len(trades)} exits · daily realized ₹{sum(t['pnl'] for t in trades):.2f}",
            )
        symbols = [p["symbol"] for p in d.get("account", {}).get("positions", [])]
        for key in list(d.get("observations", {})):
            record = db.scalar(records(db, h).where(Record.key == key))
            if not record or record.data["processed"][:10] != str(now.date()):
                del d["observations"][key]
        symbols = list(
            dict.fromkeys(symbols + list(d.get("observations", {}).values()))
        )
    if not is_open(now):
        return
    for symbol in symbols:
        m = snapshot(state.settings, symbol, None, False)
        now = clock()
        if (
            not m
            or not is_open(now)
            or not 0 <= (now - datetime.fromisoformat(m["time"])).total_seconds() <= 60
        ):
            continue
        with transaction(state) as (db, h, w):
            d = h.data
            for key, stock in list(d.get("observations", {}).items()):
                if stock != symbol:
                    continue
                observed = db.scalar(records(db, h).where(Record.key == key))
                r = observed.data
                if datetime.fromisoformat(m["time"]) <= datetime.fromisoformat(
                    r["processed"]
                ):
                    continue
                r["latest"] = m
                sign = 1 if r["direction"] == "BUY" else -1
                if (m["price"] - r["targets"][0]) * sign >= 0:
                    r["observed"] = "Target"
                elif (m["price"] - r["stop"]) * sign <= 0:
                    r["observed"] = "Stop"
                if "observed" in r:
                    del d["observations"][key]
                flag_modified(observed, "data")
            if "account" not in d:
                continue
            a = engine.Account.model_validate(d["account"])
            p = engine._position(a, symbol)
            if not p or datetime.fromisoformat(m["time"]) <= datetime.fromisoformat(
                p["opened_at"]
            ).replace(tzinfo=IST):
                continue
            risk = w.config.risk.model_copy(
                update={
                    "execution_delay_ms": 0,
                    "partial_at_pct": 0,
                    "trailing_pct": 0,
                    "breakeven_at_pct": 0,
                }
            )
            row = db.scalar(records(db, h).where(Record.key == p.get("signal")))
            tick = {
                "time": now.isoformat()[:19],
                "bar_time": str(now.date()),
                "close": m["price"],
                "open": m["price"],
                "volume": m["volume"],
            }
            engine._session(a, tick["time"])
            engine._manage_position(a, p, tick, risk)
            engine._loss_guard(a, tick["time"], risk)
            engine.mark_equity(a, tick["time"])
            if row:
                exits(d, row, a.trades)
                row.data["latest"] = m
                flag_modified(row, "data")
            d["account"] = a.model_dump(mode="json")


def analytics(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["source"]].append(r)
    result = {}
    for source, items in groups.items():
        closed = sorted(
            [r for r in items if r["exits"] and r["exits"][-1]["closed"]],
            key=lambda r: r["exits"][-1]["time"],
        )
        pnl = peak = drawdown = wins = returns = minutes = 0
        split = defaultdict(float)
        for r in closed:
            value = sum(t["pnl"] for t in r["exits"])
            split[str(r["market"].get("vcp", "Unknown"))] += value
            pnl += value
            peak = max(peak, pnl)
            drawdown = max(drawdown, peak - pnl)
            wins += value > 0
            returns += 100 * value / (r["order"]["filled"] * r["order"]["price"])
            minutes += (
                datetime.fromisoformat(r["exits"][-1]["time"])
                - datetime.fromisoformat(r["order"]["time"])
            ).total_seconds() / 60
        n = len(closed)
        result[source] = {
            "total": len(items),
            "extracted": sum(
                bool(r["entry"] and r["targets"] and r["stop"]) for r in items
            ),
            "qualified": sum(r["status"] == "Qualified" for r in items),
            "rejected": sum(r["status"] == "Rejected" for r in items),
            "duplicates": sum(r["duplicate"] for r in items),
            "stale": sum("age" in r["failed"] for r in items),
            "observedTargets": sum(r.get("observed") == "Target" for r in items),
            "observedStops": sum(r.get("observed") == "Stop" for r in items),
            "targets": sum(r["exits"][-1]["reason"] == "Target" for r in closed),
            "stops": sum(r["exits"][-1]["reason"] == "Stop-loss" for r in closed),
            "closed": n,
            "winPct": round(wins * 100 / n, 2) if n else None,
            "pnl": round(pnl, 2),
            "avgPct": round(returns / n, 2) if n else None,
            "drawdown": round(drawdown, 2),
            "minutes": round(minutes / n, 1) if n else None,
            "vcpPnl": round(split["True"], 2),
            "withoutVcp": round(split["False"], 2),
            "unknown": round(split["Unknown"], 2),
        }
    return result


async def rate(request: Request):
    state = request.app.state
    if not hasattr(state, "requests"):
        state.requests = deque()
    q = state.requests
    now = time.monotonic()
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= 120:
        raise HTTPException(429, "Try again in a minute")
    q.append(now)


router = APIRouter(prefix="/intelligence", dependencies=[Depends(rate)])


@router.get("")
def read(request: Request):
    state = request.app.state
    with transaction(state, readonly=True) as (db, h, w):
        d = h.data
        rows = [
            dict(
                row.data,
                id=row.id,
                expired=bool(
                    row.data.get("expires")
                    and row.data["expires"] < clock().isoformat()
                ),
                deleted=d["messages"]
                .get(row.data.get("message"), {})
                .get("deleted", False),
            )
            for row in db.scalars(records(db, h))
        ]
        stats = {}
        for msg in d["messages"].values():
            item = stats.setdefault(msg["source"], {"count": 0, "signals": 0})
            item.update(
                count=item["count"] + 1,
                signals=item["signals"] + msg["count"],
                last=msg["time"],
                text=msg["text"],
            )
        return {
            "sources": d["sources"],
            "dialogs": d["dialogs"],
            "connection": d["connection"]
            if state.settings.telegram_session
            else "Not configured",
            "rows": rows,
            "stats": stats,
            "analytics": analytics(rows),
            "events": d["events"],
            "options": EVENTS,
            "outbox": d["outbox"][:100],
            "audit": d["audit"][:100],
            "positions": d.get("account", {}).get("positions", []),
            "halted": w.account.halted,
            "schema": Rules.model_json_schema()["properties"],
        }


@router.post("/source/{source}")
def configure(request: Request, source: str, pref: Preference):
    with transaction(request.app.state) as (_db, h, _w):
        d = h.data
        if source not in d["dialogs"] and source not in d["sources"]:
            raise HTTPException(404, "Unknown source")
        if source == "Global" and (pref.mode == "Inherit" or pref.state != "Enabled"):
            raise ValueError("Choose a global default")
        if pref.state == "Removed":
            if source in ("Global", "Manual", "VCP"):
                raise ValueError("Built-in source")
            d["sources"].pop(source, None)
        else:
            value = pref.model_dump()
            value["rules"] = pref.rules.model_dump(exclude_unset=source != "Global")
            if source not in d["sources"]:
                value["mode"] = "Alert"
            if (
                source in d["dialogs"]
                and d["sources"].get(source, {}).get("state") != "Enabled"
            ):
                value["since"] = clock().isoformat()
                d.setdefault("cursor", {}).pop(source, None)
            elif "since" in d["sources"].get(source, {}):
                value["since"] = d["sources"][source]["since"]
            d["sources"][source] = value
        audit(
            d,
            f"{source} · {pref.state} · {d['sources'].get(source, {}).get('mode', 'Removed')}",
        )


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=4096)


@router.post("/manual")
def manual(request: Request, msg: Message):
    ingest(request.app.state, "Manual", uuid4().hex, msg.text, clock())


@router.post("/notes/{rid}")
def notes(request: Request, rid: int, msg: Message):
    with transaction(request.app.state) as (db, h, _w):
        row = db.scalar(records(db, h).where(Record.id == rid))
        if not row:
            raise HTTPException(404, "Unknown record")
        row.data = {**row.data, "notes": msg.text}
        audit(h.data, f"Note on {rid}")


@router.post("/events")
def subscriptions(request: Request, events: list[str]):
    if not set(events) <= set(EVENTS):
        raise ValueError("Unknown event")
    with transaction(request.app.state) as (_, h, _w):
        h.data["events"] = events
        audit(h.data, "Updated notification preferences")


@router.post("/reconnect")
def reconnect(request: Request):
    request.app.state.reconnect = True
