"""State transitions for an isolated replay. Historical context is immutable."""

import json
from datetime import datetime
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from . import analytics, engine
from .calendar_nse import IST
from .market import DEMO_DATE, NAMES, SECTORS, demo
from .scanner import ScannerConfig, scan
from .seed import sample_account
from .signals import EntryConfig, evaluate

SCHEDULE = {
    "health": "08:45",
    "prepare": "09:00",
    "start": "09:15",
    "stop": "15:30",
    "history": "15:45",
    "scan": "16:00",
    "watchlist": "17:00",
    "report": "18:00",
}


class Strategy(BaseModel):
    scanner: ScannerConfig = Field(default_factory=ScannerConfig)
    entry: EntryConfig = Field(default_factory=EntryConfig)
    risk: engine.RiskConfig = Field(default_factory=engine.RiskConfig)


@lru_cache(32)
def decode_history(payload):
    return json.loads(payload)


@lru_cache(32)
def candidates(encoded: str, payload: str = ""):
    history = decode_history(payload) if payload else demo()[0]
    return {
        item["symbol"]: item
        for item in scan(history, ScannerConfig.model_validate_json(encoded))
    }


def bars_count():
    return len(next(iter(demo()[1].values())))


class Workspace(BaseModel):
    _route: object = None
    account: engine.Account
    mode: Literal["live", "replay", "demo"] = "demo"
    feed_status: str = "Simulated data"
    session_date: str = DEMO_DATE
    history_json: str = ""
    tape: dict[str, list[dict]] = Field(default_factory=dict)
    baseline: dict[str, dict[str, float]] = Field(default_factory=dict)
    last_volume: dict[str, int] = Field(default_factory=dict)
    clock: str = ""
    feed_id: str = ""

    @property
    def history(self):
        return decode_history(self.history_json) if self.history_json else demo()[0]

    @property
    def prices(self):
        return self.tape if self.mode != "demo" else demo()[1]

    @property
    def length(self):
        return 75 if self.mode == "live" else len(next(iter(self.prices.values())))

    config: Strategy = Field(default_factory=Strategy)
    watchlist: list[str] = Field(
        default_factory=lambda: [
            "RELIANCE",
            "HDFCBANK",
            "INFY",
            "TCS",
            "SBIN",
            "LT",
            "SUNPHARMA",
        ]
    )
    cursor: int = 0
    playing: bool = False
    speed: int = 1
    logs: list[dict] = Field(default_factory=list)
    notifications: list[dict] = Field(default_factory=list)
    unread: int = 0
    last_scan: str = "09:15"
    schedule: dict[str, str] = Field(default_factory=lambda: SCHEDULE.copy())
    completed: dict[str, str] = Field(default_factory=dict)
    monitoring: bool = False
    sequence: int = 0

    @property
    def setups(self):
        return candidates(self.config.scanner.model_dump_json(), self.history_json)

    @property
    def now(self):
        if not self.cursor:
            return self.session_date + "T09:15"
        return (
            self.clock
            if self.mode == "live"
            else next(iter(self.prices.values()))[self.cursor - 1]["time"]
        )

    def log(
        self, kind: str, message: str, symbol: str = "", notify=False, timestamp=None
    ):
        self.sequence += 1
        record = {
            "id": f"A{self.sequence}",
            "time": timestamp or self.now,
            "kind": kind,
            "message": message,
            "symbol": symbol,
            "recorded": datetime.now(IST).isoformat(timespec="seconds"),
        }
        self.logs = [record, *self.logs[:499]]
        if notify:
            self.notifications = [record, *self.notifications[:99]]
            self.unread = min(len(self.notifications), self.unread + 1)

    def collect(self, previous):
        for event in reversed(
            self.account.events[: len(self.account.events) - previous]
        ):
            self.log(
                event["kind"],
                event["message"],
                event.get("symbol", ""),
                True,
                event["time"],
            )

    def rescan(self):
        candidates.cache_clear()
        results = self.setups
        self.last_scan = self.now[11:16]
        eligible = [
            s
            for s, row in results.items()
            if row["status"] in ("Near breakout", "Valid VCP")
        ]
        self.log(
            "scan",
            f"Scanned {len(results)} stocks · {len(eligible)} eligible VCPs",
            notify=True,
        )
        return eligible

    def advance(self, count):
        tape = self.prices
        before = len(self.account.events)
        setups = self.setups
        for i in range(self.cursor, min(self.cursor + count, self.length)):
            engine.process(
                self.account,
                {s: bars[i] for s, bars in tape.items()},
                setups,
                self.config.risk,
                self.config.entry,
                route=self._route,
            )
            self.cursor = i + 1
            if self.cursor % 3 == 0:
                self.last_scan = self.now[11:16]
        self.collect(before)
        if self.cursor == self.length:
            self.playing = False
            self.report()

    def report(self):
        s = engine.summary(self.account, self.config.risk)
        self.log(
            "summary",
            f"Paper equity ₹{s['equity']:,.2f} · day P&L ₹{s['day_pnl']:+,.2f}",
            notify=True,
        )

    def current(self, symbol):
        history, tape = self.history, self.prices
        if not self.cursor or not tape[symbol]:
            # No liquidity until the first observed interval.
            return {**history[symbol][-1], "time": self.now, "volume": 0, "rvol": 0}
        return tape[symbol][-1 if self.mode == "live" else self.cursor - 1]

    def stock(self, symbol):
        history, tape = self.history, self.prices
        setup = self.setups[symbol]
        row = setup.copy()
        bars = tape[symbol][: self.cursor]
        quote = self.current(symbol)
        price = quote["close"]
        pivot = setup["pivot"]
        entry = (
            round(pivot * (1 + self.config.entry.buffer_pct / 100), 2)
            if pivot
            else price
        )
        try:
            plan = engine.levels(entry, setup, self.config.risk)
        except ValueError:
            plan = {"stop": 0, "target": 0}
        position = next(
            (p for p in self.account.positions if p["symbol"] == symbol), None
        )
        if position:
            entry = position["entry"]
            plan = {k: position[k] for k in ("stop", "target")}
        if bars:
            row.update(
                price=price,
                change=round(100 * (price / history[symbol][-1]["close"] - 1), 2),
                volume=self.last_volume.get(symbol, sum(b["volume"] for b in bars)),
                rvol=quote["rvol"],
                distance=round(100 * (pivot - price) / pivot, 2) if pivot else 0,
            )
            if setup["status"] in ("Valid VCP", "Near breakout"):
                decision = evaluate(
                    setup,
                    quote,
                    self.config.entry,
                    session_open=quote.get("session_open", bars[0]["open"]),
                    closed=quote.get("closed", True),
                )
                signal = next(
                    (
                        v
                        for v in self.account.signals
                        if v["symbol"] == symbol and v["time"][:10] == self.session_date
                    ),
                    None,
                )
                row["reasons"] = [decision["reason"], *setup["reasons"]]
                if signal:
                    row["status"] = (
                        "Invalidated pattern"
                        if signal["status"] == "Failed"
                        else "Breakout detected"
                    )
                    row["reasons"] = [signal["reason"], *setup["reasons"]]
                elif row["swing_low"] and price < row["swing_low"]:
                    row["status"] = "Invalidated pattern"
                    row["reasons"] = [
                        "Price undercut the last swing low",
                        *setup["reasons"],
                    ]
                elif 0 <= row["distance"] <= self.config.scanner.near_pct:
                    row["status"] = "Near breakout"
                else:
                    row["status"] = "Valid VCP"
        samples = (
            ([history[symbol][-1]["close"]] + [p["close"] for p in bars])
            if bars
            else [p["close"] for p in history[symbol][-24:]]
        )
        return {
            **row,
            **plan,
            "name": NAMES.get(symbol, symbol),
            "sector": SECTORS.get(symbol, "NSE"),
            "spark": samples,
            "entry": entry,
        }

    def snapshot(self):
        history, _ = demo()
        days = next(iter(history.values()))
        return {
            **self.model_dump(
                mode="json",
                exclude={
                    "account",
                    "completed",
                    "history_json",
                    "tape",
                    "baseline",
                    "last_volume",
                    "feed_id",
                },
            ),
            "date": self.session_date,
            "demo_universe": list(NAMES),
            "time": self.now[11:16],
            "length": self.length,
            "stocks": [self.stock(s) for s in self.history],
            "summary": engine.summary(self.account, self.config.risk),
            "metrics": analytics.metrics(self.account, self.config.risk),
            "signals": [{**s, "price": s["entry"]} for s in self.account.signals],
            "positions": self.account.positions,
            "orders": self.account.orders,
            "trades": self.account.trades,
            "auto": self.account.auto,
            "halted": self.account.halted,
            "range": {"start": days[0]["time"], "end": days[-1]["time"]},
        }

    def reset(self, mode: Literal["sample", "empty"]):
        self.cursor = 0
        self.playing = False
        self.notifications = []
        self.unread = 0
        # A reset never silently overrides an emergency halt.
        halted = self.account.halted
        auto = self.account.auto
        if mode == "sample":
            self.config = Strategy(risk=engine.legacy_risk())
            self.account = sample_account()
        else:
            self.account = engine.new_account(self.config.risk)
            engine.mark_equity(self.account, self.now)
        self.account.halted = halted
        self.account.auto = auto
        self.log(
            "account",
            "Sample portfolio restored"
            if mode == "sample"
            else "Started an empty paper account",
        )
        self.rescan()
        if mode == "sample":
            self.advance(12)


def initial():
    state = Workspace(account=engine.new_account(engine.RiskConfig()))
    state.reset("sample")
    return state
