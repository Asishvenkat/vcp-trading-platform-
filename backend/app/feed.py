"""FYERS market observations may only enter the local paper engine."""

import json
import threading
from datetime import datetime, timedelta
from queue import Empty, Queue
from statistics import fmean
from uuid import uuid4

from . import engine, jobs
from .brokers import FyersBroker
from .calendar_nse import IST, is_open, is_session
from .db import Desk
from .desk import Workspace
from .ingest import ticker


def dataset(settings, symbols, start, end):
    from .fyers_data import load

    if not 1 <= len(symbols) <= 20 or len(set(symbols)) != len(symbols):
        raise ValueError("Select 1–20 distinct NSE equities")
    if not 0 <= (end - start).days < 90 or end > datetime.now(IST).date():
        raise ValueError("Choose up to 90 days through today")
    if not settings.fyers_access_token:
        raise ValueError("Authorize FYERS market data in Broker settings first")
    return load(FyersBroker(settings), symbols, start.isoformat(), end.isoformat())


def prepare(history, tapes, day, mode):
    prior = {}
    baseline = {}
    bars = {}
    for s, rows in history.items():
        prior[s] = [b for b in rows if b["time"][:10] < day][-452:]
        if not prior[s]:
            raise ValueError(f"Missing prior daily history for {s}")
        slots = {}
        for d in sorted(d for d in tapes[s] if d < day)[-20:]:
            for bar in tapes[s][d]:
                slots.setdefault(bar["time"][11:16], []).append(bar["volume"])
        baseline[s] = {k: fmean(v) for k, v in slots.items()}
        bars[s] = tapes[s].get(day, []) if mode == "replay" else []
    if mode == "replay":
        times = {tuple(b["time"] for b in series) for series in bars.values()}
        if len(times) != 1 or not next(iter(times)):
            raise ValueError(
                "Replay requires matching five-minute sessions for all symbols"
            )
    return json.dumps(prior, separators=(",", ":")), baseline, bars


def attach(w, prepared, day, mode):
    payload, baseline, bars = prepared
    if w.mode == "live":
        held = {p["symbol"] for p in w.account.positions}
        if held.difference(bars):
            raise ValueError("Include all open positions when changing live symbols")
    same = mode == w.mode == "live" and day == w.session_date
    if same:
        bars = {s: w.tape.get(s, []) for s in bars}
    else:
        w.clock = ""
        w.last_volume = {}
        w.cursor = 0
        engine.mark_equity(w.account, day + "T09:15")
    w.mode = mode
    w.feed_id = uuid4().hex
    w.session_date = day
    w.history_json = payload
    w.baseline = baseline
    w.tape = bars
    w.playing = False
    w.feed_status = "Awaiting FYERS quotes" if mode == "live" else "FYERS history"
    w.watchlist = [s for s in w.watchlist if s in bars]
    w.rescan()


def delivery_defaults(risk):
    if risk.cost_model == "flat":
        # Preserve allocation limits and strategy settings when leaving the legacy sample.
        defaults = engine.RiskConfig()
        for key in (
            "cost_model",
            "brokerage_bps",
            "expenses_bps",
            "exchange_bps",
            "stamp_bps",
            "gst_pct",
        ):
            setattr(risk, key, getattr(defaults, key))


def switch(state, mode, symbols, day, *, expected=None):
    if mode != "demo":
        if not day or (mode == "replay" and not is_session(day)):
            raise ValueError("Choose a trading session")
        symbols = [ticker(s) for s in symbols]
        data = prepare(
            *dataset(state.settings, symbols, day, day), day.isoformat(), mode
        )
    with state.store.transaction() as db:
        current = db.get(Desk, 1, with_for_update=True)
        old = Workspace.model_validate(current.body)
        if expected and (old.mode != "live" or old.feed_id != expected):
            return
        old.playing = False
        if old.mode in ("demo", "live"):
            db.merge(
                Desk(
                    id=2 if old.mode == "demo" else 3,
                    revision=current.revision,
                    body=old.model_dump(mode="json"),
                )
            )
            db.flush()
        saved = db.get(Desk, 2 if mode == "demo" else 3)
        if mode != "replay" and saved:
            new = Workspace.model_validate(saved.body)
        else:
            config = old.config.model_copy(deep=True)
            risk = config.risk
            delivery_defaults(risk)
            risk.stop_mode = "fixed"
            risk.stop_pct = 0.5
            new = Workspace(
                config=config, account=engine.new_account(risk), schedule=old.schedule
            )
            new.account.auto = old.account.auto
        if mode != "demo":
            attach(new, data, day.isoformat(), mode)
        new.account.halted = old.account.halted or new.account.halted
        new.log("feed", f"Selected {mode} data · paper orders only")
        current.body = new.model_dump(mode="json")
        current.revision += 1
    state.playing = False
    state.feed.restart(mode == "live")


def fresh(stamp, now):
    quote = datetime.fromisoformat(stamp)
    if quote.tzinfo is None:
        quote = quote.replace(tzinfo=IST)
    return is_open(now) and is_open(quote) and 0 <= (now - quote).total_seconds() <= 15


def consume(w, events, now):
    """Fold cumulative traded quantities into observed five-minute buckets."""
    before = len(w.account.events)
    setup = w.setups
    for event in sorted(events, key=lambda e: e["time"]):
        s = event["symbol"]
        if s not in w.tape or event.get("simulated") or not fresh(event["time"], now):
            continue
        at = (
            datetime.fromisoformat(event["time"])
            .astimezone(IST)
            .replace(tzinfo=None, microsecond=0)
        )
        stamp = at.isoformat(timespec="seconds")
        if stamp[:10] != w.session_date or stamp < w.clock:
            continue
        price, volume = event["price"], event["volume"]
        series = w.tape[s]
        prev = series[-1] if series else None
        if prev and (
            volume < w.last_volume[s]
            or (
                stamp == prev["time"]
                and volume == w.last_volume[s]
                and price == prev["close"]
                and event.get("spread") == prev.get("spread")
            )
        ):
            continue
        end = (at.replace(second=0) + timedelta(minutes=5 - at.minute % 5)).isoformat(
            timespec="minutes"
        )
        closed_bar = None
        if not prev or prev["bar_time"] != end:
            if prev and not prev["closed"] and end[:10] == prev["bar_time"][:10]:
                prev["closed"] = True
                if w.config.entry.mode == "close" and fresh(prev["time"], now):
                    closed_bar = {**prev, "time": stamp}
            series.append(
                {
                    "time": stamp,
                    "bar_time": end,
                    "open": price,
                    "high": price,
                    "low": price,
                    "volume": 0,
                    "closed": False,
                    "tick": True,
                    "source": "fyers",
                }
            )
        bar = series[-1]
        # Never treat an accumulated day's quantity as a single candle on reconnect.
        previous = w.last_volume.get(s, 0 if end.endswith("09:20") else volume)
        if prev and (at - datetime.fromisoformat(prev["time"])).total_seconds() > 300:
            previous = volume
        bar["volume"] += max(0, volume - previous)
        w.last_volume[s] = volume
        mean = w.baseline[s].get(end[11:16], 0)
        bar.update(
            time=stamp,
            high=max(bar["high"], price),
            low=min(bar["low"], price),
            close=price,
            spread=event.get("spread") if event.get("spread") is not None else 99,
            session_open=event.get("day_open") or 0,
            rvol=bar["volume"] / mean if mean else 0,
        )
        w.clock = stamp
        w.cursor = max(w.cursor, len(series))
        w.feed_status = "FYERS connected"
        if bar["session_open"] > 0:
            w.account.session_opens[s] = bar["session_open"]
        if bar["spread"] >= 99:
            # One-sided books still mark holdings, but cannot support a simulated fill.
            for position in w.account.positions:
                if position["symbol"] == s:
                    engine._price_position(position, price)
                    engine.mark_equity(w.account, stamp)
                    break
        else:
            engine.process(
                w.account,
                {s: {**bar, "closed_bar": closed_bar}},
                setup,
                w.config.risk,
                w.config.entry,
                route=w._route,
            )
    # Retain intraday marks at minute granularity and older daily closing marks.
    marks = {
        p["time"][: 16 if p["time"].startswith(w.session_date) else 10]: p
        for p in w.account.equity_curve
    }
    w.account.equity_curve = list(marks.values())
    w.collect(before)


class Feed:
    """One read-only socket with bounded buffering and a single ledger writer."""

    def __init__(self, state):
        self.state = state
        self.cancel = threading.Event()
        self.lock = threading.Lock()

    def restart(self, active):
        self.cancel.set()
        if active:
            self.cancel = threading.Event()
            threading.Thread(target=self.run, args=(self.cancel,), daemon=True).start()

    def status(self, feed_id, message, alert=False):
        with jobs.change(self.state.store, self.state.settings) as w:
            if w.feed_id == feed_id and w.feed_status != message:
                w.feed_status = message
                w.log("feed", message, notify=alert)

    def run(self, cancel):
        with self.lock:
            while not cancel.is_set():
                w = Workspace.model_validate(self.state.store.read().body)
                if w.mode != "live":
                    return
                try:
                    now = datetime.now(IST)
                    if not is_session(now.date()) or now.hour < 9:
                        self.status(w.feed_id, "NSE closed")
                    elif w.session_date != now.date().isoformat():
                        switch(
                            self.state,
                            "live",
                            list(w.history),
                            now.date(),
                            expected=w.feed_id,
                        )
                        return
                    elif not is_open(now):
                        self.status(w.feed_id, "NSE closed")
                    else:
                        self.pump(w, cancel)
                except Exception:  # noqa: BLE001 - keep secrets and upstream payloads private
                    self.status(
                        w.feed_id,
                        "FYERS unavailable · check authorization and data socket",
                        True,
                    )
                cancel.wait(15)

    def pump(self, w, cancel):
        stream = FyersBroker(self.state.settings)
        queue = Queue(maxsize=4096)
        stop = threading.Event()

        def listen():
            try:
                stream.stream(list(w.history), queue.put_nowait, stop)
            except Exception:  # noqa: BLE001 - no upstream payloads in logs
                jobs.logger.warning("FYERS observation stream ended")
            finally:
                stop.set()

        reader = threading.Thread(target=listen, daemon=True)
        reader.start()
        last = datetime.now(IST)
        try:
            while not cancel.wait(0.25) and is_open(datetime.now(IST)):
                now = datetime.now(IST)
                if stop.is_set() or (now - last).total_seconds() > 45:
                    raise ValueError("Disconnected")
                events = []
                while len(events) < 4096:
                    try:
                        events.append(queue.get_nowait())
                    except Empty:
                        break
                if events:
                    with jobs.change(self.state.store, self.state.settings) as current:
                        if current.feed_id != w.feed_id:
                            return
                        consume(current, events, now)
                        if current.clock and fresh(current.clock, now):
                            last = now
        finally:
            stop.set()
            reader.join(timeout=3)
            if not cancel.is_set() and not is_open(datetime.now(IST)):
                self.status(w.feed_id, "NSE closed")
