"""Offline checks for the paper boundary and persisted FYERS account."""

from datetime import date, datetime

from app import engine, feed, jobs
from app.calendar_nse import IST
from app.desk import Workspace
from app.market import demo


def fixture_data(settings, symbols, start, end):
    daily, tape = demo()
    return (
        {s: daily[s] for s in symbols},
        {
            s: {
                "2026-06-12": [
                    {**b, "source": "fyers", "session_open": tape[s][0]["open"]}
                    for b in tape[s]
                ]
            }
            for s in symbols
        },
    )


def test_replay_does_not_replace_demo(client, monkeypatch):
    original = client.get("/api/state").json()
    payload = {"mode": "replay", "date": "2026-06-12", "symbols": ["RELIANCE"]}
    assert client.post("/api/feed", json=payload).status_code == 422
    monkeypatch.setattr(feed, "dataset", fixture_data)
    assert client.post("/api/feed", json=payload).is_success
    assert client.get("/api/stocks/RELIANCE").json()["intraday"] == []
    assert client.post("/api/replay", json={"action": "step"}).is_success
    state = client.get("/api/state").json()
    assert state["mode"] == "replay" and len(state["stocks"]) == 1
    assert state["config"]["risk"]["stop_pct"] == 0.5
    assert len(client.get("/api/stocks/RELIANCE").json()["intraday"]) == 1
    assert client.post("/api/feed", json={"mode": "demo"}).is_success
    assert client.get("/api/state").json()["summary"] == original["summary"]


def test_live_entries_carry_overnight_and_gap_stop(client, monkeypatch):
    state = client.app.state
    monkeypatch.setattr(state.feed, "restart", lambda enabled: None)
    monkeypatch.setattr(feed, "dataset", fixture_data)
    monkeypatch.setattr(
        Workspace,
        "setups",
        property(
            lambda self: {
                "RELIANCE": {
                    "pivot": 100,
                    "status": "Near breakout",
                    "price": 99,
                    "score": 95,
                    "liquid": True,
                }
            }
        ),
    )

    def observe(day, price):
        at = datetime.fromisoformat(day + "T09:17:00").replace(tzinfo=IST)
        feed.switch(state, "live", ["RELIANCE"], date.fromisoformat(day))
        event = {
            "time": at.isoformat(),
            "symbol": "RELIANCE",
            "price": price,
            "spread": 0.04,
            "day_open": price,
            "volume": 200000,
        }
        with jobs.change(state.store, state.settings) as w:
            w.baseline = {"RELIANCE": {"09:20": 50000}}
            feed.consume(w, [event, event], at)
        return Workspace.model_validate(state.store.read().body).account

    a = observe("2026-06-15", 100.4)
    assert len(a.positions) == len(a.orders) == 1
    assert a.positions[0]["stop"] == round(a.positions[0]["entry"] * 0.995, 2)
    feed.switch(state, "demo", [], None)
    b = observe("2026-06-16", 96)
    assert not b.positions and b.trades[0]["pnl"] < 0
    assert b.cash == round(a.capital + b.realized, 2)
    assert len(b.orders) == 2 and engine.reconcile(b)["ok"]
