"""Offline checks for the paper boundary and persisted FYERS account."""

from datetime import date, datetime

import pytest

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


@pytest.mark.parametrize("mode, delay", [("Alert", 0), ("Paper", 0), ("Paper", 1000)])
def test_live_entries_carry_overnight_and_gap_stop(client, monkeypatch, mode, delay):
    assert client.post(
        "/api/intelligence/source/VCP",
        json={
            "mode": mode,
            "rules": {"max_trade_pct": 1, "stop_pct": 1} if delay else {},
        },
    ).is_success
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
            w.config.risk.execution_delay_ms = delay
            w.baseline = {"RELIANCE": {"09:20": 50000}}
            feed.consume(w, [event, event], at)
        return Workspace.model_validate(state.store.read().body).account

    a = observe("2026-06-15", 100.4)
    row = client.get("/api/intelligence").json()["rows"][0]
    assert row["market"]["provider"] == "FYERS"
    if mode == "Alert":
        assert row["outcome"] == "Alert only"
        assert not a.orders and not a.positions
        return
    if delay:
        assert row["outcome"] == "Paper pending" and not a.positions
        at = datetime.fromisoformat("2026-06-15T09:17:02").replace(tzinfo=IST)
        event = {
            "time": at.isoformat(),
            "symbol": "RELIANCE",
            "price": 100.45,
            "spread": 0.04,
            "day_open": 100.4,
            "volume": 220000,
        }
        with jobs.change(state.store, state.settings) as w:
            feed.consume(w, [event], at)
            position = w.account.positions[0]
            assert position["qty"] * position["entry"] <= w.account.capital * 0.01
            assert position["stop"] == round(position["entry"] * 0.99, 2)
        row = client.get("/api/intelligence").json()["rows"][0]
        assert row["outcome"] == "Paper opened" and row["order"]["status"] == "Filled"
        return
    assert len(a.positions) == len(a.orders) == 1
    assert a.positions[0]["stop"] == round(a.positions[0]["entry"] * 0.995, 2)
    feed.switch(state, "demo", [], None)
    b = observe("2026-06-16", 96)
    assert not b.positions and b.trades[0]["pnl"] < 0
    assert b.cash == round(a.capital + b.realized, 2)
    assert len(b.orders) == 2 and engine.reconcile(b)["ok"]
    assert len(client.get("/api/intelligence").json()["rows"][0]["exits"]) == 1
