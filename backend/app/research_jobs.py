"""IST daily scans, scoped to saved operator choices."""

from datetime import timedelta

from fastapi import Request
from pydantic import Field

from .builder import evaluate
from .calendar_nse import is_session
from .db import Record
from .intelligence import clock, decide, notify, records, transaction
from .lab import Strict, router, save
from .recommendations import snapshot
from .studies import Study, dataset


class Schedule(Strict):
    strategy: str
    watchlist: str
    at: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    enabled: bool = True


@router.post("/schedule")
def schedule(request: Request, q: Schedule):
    with transaction(request.app.state) as (_, h, _w):
        d = h.data
        if q.strategy not in d.get("strategies", {}) or q.watchlist not in d.get(
            "lists", {}
        ):
            raise ValueError("Select a strategy and watchlist")
        d.setdefault("schedules", {})[q.strategy] = q.model_dump()


def research(state):
    now = clock()
    if not is_session(now.date()):
        return
    with transaction(state) as (_, h, w):
        d = h.data
    for name, schedule in d.get("schedules", {}).items():
        definition = d["strategies"].get(name)
        symbols = d["lists"].get(schedule["watchlist"])
        if (
            not definition
            or not definition["active"]
            or not symbols
            or not schedule["enabled"]
            or schedule.get("last") == str(now.date())
            or now.strftime("%H:%M") < schedule["at"]
        ):
            continue
        q = Study(
            symbols=symbols, start=now.date() - timedelta(days=450), end=now.date()
        )
        times, data, _ = dataset(state, q, w.config.scanner)
        rows = []
        for s in q.symbols:
            b = next(data[t][s] for t in reversed(times) if s in data[t])
            action, checks = evaluate(definition, b)
            rows.append(
                {"symbol": s, "action": action, "checks": checks, "time": b["time"]}
            )
            if action != "BUY":
                continue
            source = "Strategy " + name
            key = f"{source}:{s}:{now.date()}"
            m = snapshot(state.settings, s, w.config.scanner)
            price = b["close"]
            r = {
                "symbol": s,
                "entry": [price, price],
                "targets": [price * (1 + definition["target_pct"] / 100)],
                "stop": price * (1 - definition["stop_pct"] / 100),
                "direction": "BUY",
                "category": "SWING",
                "confidence": 100,
                "review": (now.date() - q.start.fromisoformat(b["time"])).days > 4,
                "time": now.isoformat(),
                "original": name + " · " + b["time"],
                "conditions": checks,
            }
            with transaction(state) as (db, hub, ws):
                if (
                    hub.data["sources"].get(source, {}).get("state") == "Enabled"
                    and hub.data["strategies"].get(name) == definition
                    and not db.scalar(records(db, hub).where(Record.key == key))
                ):
                    decide(db, hub, ws, key, source, r, m, clock())
        save(state, "Scheduled", {"strategy": name, "rows": rows})
        with transaction(state) as (_, hub, _w):
            hub.data["schedules"][name]["last"] = str(now.date())
            notify(hub.data, "Research", name + " scan complete")
