from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import auth, engine, jobs
from app.calendar_nse import IST
from app.desk import Workspace
from app.main import create_app


def read(client):
    resp = client.get("/api/state")
    assert resp.status_code == 200, resp.text[:400]
    return resp.json()


def test_login_throttle_expires_inactive_clients(monkeypatch):
    attempts = auth.Attempts()
    attempts.MAX_CLIENTS = 2
    now = 0
    monkeypatch.setattr(auth.time, "monotonic", lambda: now)
    attempts.check("active")
    attempts.check("idle")
    now = 1
    for _ in range(9):
        attempts.check("active")
    for key in ("active", "new"):
        with pytest.raises(auth.HTTPException) as error:
            attempts.check(key)
        assert error.value.status_code == 429
    now = 60
    attempts.check("new")
    attempts.check("active")
    assert set(attempts.requests) == {"active", "new"}


def test_session_protection(settings):
    settings.password_hash = auth.SecretStr(auth.hasher.hash("local-test"))
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/health").json()["execution"] == "paper"
        assert c.get("/api/state").status_code == 401
        assert c.post("/api/orders", json={}).status_code == 403
        with pytest.raises(WebSocketDisconnect), c.websocket_connect("/api/stream"):
            pass
        c.headers.update({"X-Pivot": "app"})
        assert c.post("/api/auth/login", json={"demo": True}).status_code == 401
        assert (
            c.post(
                "/api/auth/login", json={"username": "Trader", "password": "wrong"}
            ).status_code
            == 401
        )
        valid = c.post(
            "/api/auth/login",
            json={"username": settings.operator_name, "password": "local-test"},
        )
        assert valid.status_code == 200
        assert "HttpOnly" in valid.headers["set-cookie"]
        assert (
            c.post("/api/scan", headers={"Origin": "https://other.example"}).status_code
            == 403
        )
        assert c.get("/api/state").status_code == 200
        with c.websocket_connect("/api/stream") as socket:
            snapshot = socket.receive_json()
            assert len(snapshot["quotes"]) == 60
        logout = c.post("/api/auth/logout")
        assert "HttpOnly" in logout.headers["set-cookie"]
        assert "SameSite=strict" in logout.headers["set-cookie"]
        assert c.get("/api/state").status_code == 401


def test_replay_roundtrip(client):
    sample = read(client)
    assert sample["cursor"] == 12 and sample["positions"] and sample["trades"]
    assert client.post("/api/reconcile").json()["ok"]
    assert "RELIANCE" in client.post("/api/scan").json()["eligible"]
    assert "RELIANCE" not in client.post("/api/watch/RELIANCE").json()["watchlist"]
    assert client.post("/api/replay", json={"action": "empty"}).status_code == 200
    assert client.get("/api/stocks/RELIANCE").json()["intraday"] == []
    assert (
        client.post("/api/replay", json={"action": "step", "count": 4}).status_code
        == 200
    )
    assert len(client.get("/api/stocks/RELIANCE").json()["intraday"]) == 4
    assert read(client)["positions"][0]["symbol"] == "RELIANCE"
    client.post("/api/replay", json={"action": "step", "count": 75})
    end = read(client)
    assert end["time"] == "15:30" and not end["playing"]
    assert {"Partial profit", "Stop-loss", "Target"} <= {
        t["reason"] for t in end["trades"]
    }
    assert any(s["status"] == "Failed" for s in end["signals"])
    assert client.post("/api/reconcile").json()["ok"]
    key = end["trades"][0]["id"]
    assert (
        client.post("/api/trades/" + key, json={"notes": "review"}).json()["notes"]
        == "review"
    )
    assert end["unread"]
    client.post("/api/read")
    assert read(client)["unread"] == 0
    assert client.get("/api/stocks/UNKNOWN").status_code == 404


def test_orders_serialized_and_halt(client):
    ticket = {"symbol": "INFY", "side": "BUY", "qty": 3, "client_id": "example-001"}

    def submit(_):
        return client.post("/api/orders", json=ticket).json()

    with ThreadPoolExecutor(4) as pool:
        fills = list(pool.map(submit, range(4)))
    assert {f["status"] for f in fills} == {"Filled"}
    assert len({f["id"] for f in fills}) == 1
    assert client.post("/api/orders", json={**ticket, "qty": 1}).status_code == 422
    client.post("/api/controls", json={"halted": True})
    assert (
        client.post(
            "/api/orders", json={**ticket, "symbol": "ITC", "client_id": "example-002"}
        ).json()["status"]
        == "Rejected"
    )
    assert (
        client.post(
            "/api/orders", json={**ticket, "side": "SELL", "client_id": "example-003"}
        ).json()["filled"]
        == 3
    )
    assert client.post("/api/reconcile").json()["ok"]
    client.post("/api/replay", json={"action": "empty"})
    assert read(client)["halted"]
    assert client.post("/api/orders", json={**ticket, "qty": -1}).status_code == 422
    assert client.post("/api/orders", json={**ticket, "live": True}).status_code == 422


def test_config_and_ledger(client):
    cfg = read(client)["config"]
    cfg["entry"]["buffer_pct"] = 2
    assert client.post("/api/config", json=cfg).status_code == 422
    cfg["entry"]["buffer_pct"] = 0.2
    cfg["risk"]["capital"] = 234567
    assert client.post("/api/config", json=cfg).status_code == 200
    client.post("/api/replay", json={"action": "empty"})
    client.post("/api/controls", json={"auto": False})
    client.post("/api/replay", json={"action": "step", "count": 10})
    s = read(client)
    assert s["summary"]["cash"] == 234567 and not s["orders"] and s["signals"]
    assert client.get("/api/schema").json()["risk"]["stop_mode"]["enum"]
    assert client.post("/api/schedule", json=s["schedule"]).status_code == 200


def test_scheduled_holiday_and_once(client, settings):
    store = client.app.state.store

    def at(day, clock):
        return datetime.fromisoformat(day + "T" + clock).replace(tzinfo=IST)

    before = store.read().revision
    jobs.scheduled(store, settings, at("2026-01-26", "09:00"))
    assert store.read().revision == before
    for _ in range(2):
        jobs.scheduled(store, settings, at("2026-06-12", "09:15"))
    state = Workspace.model_validate(store.read().body)
    assert state.monitoring and state.completed.keys() >= {
        "candles",
        "developing",
        "start",
    }
    assert (
        sum(log["message"] == "Session monitoring started" for log in state.logs) == 1
    )
    assert engine.reconcile(state.account)["ok"]


def test_ticket_preview_is_a_detached_copy(client):
    ticket = {"symbol": "INFY", "side": "BUY", "client_id": "preview0001"}
    prior = read(client)
    estimate = client.post("/api/orders/preview", json=ticket).json()
    assert (
        estimate["position"]["stop"]
        < estimate["order"]["price"]
        < estimate["position"]["target"]
    )
    assert read(client) == prior
    actual = client.post("/api/orders", json=ticket).json()
    assert actual == estimate["order"]
    assert read(client)["summary"]["cash"] == estimate["cash"]
