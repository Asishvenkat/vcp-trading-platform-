from app import brokers


def test_sync(client, monkeypatch):
    monkeypatch.setattr(
        brokers.FyersBroker,
        "history",
        lambda *_: [
            {
                "time": "2025-01-02",
                "open": 100,
                "high": 110,
                "low": 92,
                "close": 104,
                "volume": 200,
            }
        ],
    )
    client.post(
        "/api/catalog/universe",
        content="symbol,name\nINFY,Infosys",
        headers={"content-type": "text/csv"},
    )
    for _ in range(2):
        assert (
            client.post(
                "/api/lab/sync",
                json={"symbols": ["INFY"], "start": "2025-01-02", "end": "2025-01-02"},
            ).json()["accepted"]
            == 1
        )
    assert len(client.get("/api/catalog/INFY/candles").json()) == 1


def test_tickets(client):
    t = {"symbol": "INFY", "qty": 4}
    path = "/api/lab/ticket"
    key = client.post(path, json=t).json()["id"]
    assert (
        client.post(path, json={**t, "action": "modify", "id": key, "qty": 2}).json()[
            "qty"
        ]
        == 2
    )
    assert (
        client.post(path, json={**t, "action": "cancel", "id": key}).json()["status"]
        == "Cancelled"
    )
    assert client.get("/api/lab/portfolio").json()["reconciliation"]["ok"]


def test_charges():
    from app.engine import RiskConfig, _cost

    r = RiskConfig(stt_sell_bps=10, stamp_bps=5)
    assert _cost(100, 100, r, "SELL") - _cost(100, 100, r) == 5


def seed(client):
    for path, body in [
        ("universe", "symbol,name\nINFY,Infosys"),
        (
            "candles",
            "symbol,time,open,high,low,close,volume\nINFY,2025-01-02,100,105,98,101,10000\nINFY,2025-01-03,102,108,100,106,10000",
        ),
    ]:
        assert client.post(
            "/api/catalog/" + path, content=body, headers={"content-type": "text/csv"}
        ).is_success


WINDOW = {"symbols": ["INFY"], "start": "2025-01-02", "end": "2025-01-03"}


def test_prefix(client):
    seed(client)
    a = client.post("/api/lab/study", json={**WINDOW, "cursor": 1}).json()
    b = client.post("/api/lab/study", json=WINDOW).json()
    assert a["bars"] == b["bars"][:1]
    assert not a["runs"][0]["orders"]
    assert b["runs"][0]["orders"][-1]["quote"] == 102


def test_strategy(client):
    seed(client)
    spec = {
        "name": "Growth",
        "entry": [{"rules": [{"metric": "close", "op": ">", "value": "open"}]}],
        "exit": [{"rules": [{"metric": "rsi", "op": ">", "value": 80}]}],
    }
    assert client.post("/api/lab/strategy", json=spec).json() == 1
    params = {**WINDOW, "strategies": ["Growth"]}
    assert (
        client.post("/api/lab/screen", json=params).json()["rows"][0]["action"] == "BUY"
    )
    assert client.post("/api/lab/study", json=params).json()["runs"][0]["orders"]
    assert client.post("/api/lab/strategy?remove=true", json=spec).json() == 2


def test_archive_isolated(client):
    from app.telegram_feed import status

    status(client.app.state, {"-1": "Chat"})
    client.post("/api/intelligence/source/-1", json={})
    data = {
        "source": "-1",
        "chat_id": 1,
        "start": "2024-01-01",
        "end": "2025-01-04",
        "messages": [
            {
                "type": "message",
                "id": 1,
                "date_unixtime": 1735785000,
                "text": "BUY INFY @ 100 SL 98 TGT 105",
            }
        ],
    }
    assert (
        client.post("/api/lab/archive", json=data).json()["rows"][0]["outcome"]
        == "No data"
    )
    assert client.post("/api/lab/archive", json=data).json()["duplicates"] == 1
    assert not client.get("/api/intelligence").json()["rows"]


def test_named_list(client):
    seed(client)
    response = client.post(
        "/api/lab/lists", json={"name": "Core", "symbols": ["infy", "INFY"]}
    )
    assert response.json()["rows"][0]["close"] == 106
    assert client.get("/api/lab/library").json()["lists"]["Core"] == ["INFY"]


def test_exports(client):
    from app.reporting import cell

    assert cell(" =1").startswith("'")
    for fmt, marker in [("xlsx", b"PK"), ("pdf", b"%PDF"), ("csv", b"\xef\xbb\xbf")]:
        assert client.get("/api/lab/export/portfolio?fmt=" + fmt).content.startswith(
            marker
        )
    assert client.get("/api/lab/health").json()["database"] == "Connected"


def test_pdf_safe():
    from io import BytesIO

    from pypdf import PdfReader

    from app.reporting import export

    value = ") Tj ET malicious"
    body, _ = export([{"source": value}], "pdf")
    assert value in PdfReader(BytesIO(body)).pages[0].extract_text()


def test_master(client, monkeypatch):
    from types import SimpleNamespace

    import httpx

    monkeypatch.setattr(
        httpx,
        "get",
        lambda *_args, **_kwargs: SimpleNamespace(
            text="1,Company,1,2,3,4,5,6,7,NSE:INFY-EQ", raise_for_status=lambda: None
        ),
    )
    assert client.post("/api/lab/master").json() == {"equities": 1}


def test_same_open():
    from app.engine import RiskConfig
    from app.studies import Study, simulate

    q = Study(**{**WINDOW, "symbols": ["INFY", "TCS"]})
    b = {"open": 100, "high": 102, "close": 101, "low": 99, "volume": 100000}
    times = [WINDOW["start"], WINDOW["end"]]

    def size(low):
        data = {t: {s: b.copy() for s in q.symbols} for t in times}
        data[times[1]]["INFY"]["low"] = low
        result = simulate(times, data, {}, q, RiskConfig(), "Momentum", None)
        return next(o["filled"] for o in result["orders"] if o["symbol"] == "TCS")

    assert size(90) == size(99) > 0


def test_latency_settlement_and_restart(client, monkeypatch):
    from datetime import datetime, timedelta

    from app import lab, recommendations
    from app.calendar_nse import IST

    now = datetime(2026, 6, 12, 10, tzinfo=IST)
    monkeypatch.setattr(lab, "clock", lambda: now)
    quote = {"price": 100, "time": now.isoformat(), "volume": 10000}
    monkeypatch.setattr(recommendations, "snapshot", lambda *_: quote)
    with lab.transaction(client.app.state) as (db, _h, w):
        from app.db import Desk

        row = db.get(Desk, 1)
        w.config.risk.latency_seconds = 5
        row.body = w.model_dump(mode="json")
    client.post("/api/lab/ticket", json={"symbol": "XYZ", "qty": 10, "limit": 101})
    lab.settle(client.app.state)
    assert not client.get("/api/lab/portfolio").json()["positions"]
    now += timedelta(seconds=10)
    quote["time"] = now.isoformat()
    lab.settle(client.app.state)
    lab.settle(client.app.state)
    result = client.get("/api/lab/portfolio").json()
    assert result["positions"][0]["qty"] == 10 and len(result["orders"]) == 1
    assert result["reconciliation"]["ok"]
    assert client.post("/api/lab/control/reset").status_code == 422
    client.post("/api/lab/control/pause")
    client.post("/api/lab/control/reset")
    assert client.get("/api/lab/history").json()[0]["kind"] == "account"


def test_guardrails():
    from app import engine

    risk = engine.RiskConfig(capital=10000, sector_limit_pct=5, drawdown_limit_pct=5)
    a = engine.new_account(risk)
    bar = {"time": "2026-06-12", "close": 100, "volume": 50000}
    assert "Sector" in engine.order(a, "XYZ", "BUY", 6, bar, {}, risk)["reason"]
    a.equity_curve = [{"time": "2026-06-11", "equity": 12000}]
    assert "Drawdown" in engine.order(a, "XYZ", "BUY", 1, bar, {}, risk)["reason"]


def test_conflict_and_expiry(client, monkeypatch):
    from datetime import datetime, timedelta

    from app import intelligence
    from app.calendar_nse import IST

    now = datetime(2026, 6, 12, 10, tzinfo=IST)
    monkeypatch.setattr(intelligence, "clock", lambda: now)
    monkeypatch.setattr(
        intelligence,
        "snapshot",
        lambda *_: {
            "provider": "FYERS",
            "time": now.isoformat(),
            "price": 100,
            "volume": 80000,
        },
    )
    for text in ("BUY INFY @ 100 SL 98 TGT 106", "SELL INFY @ 100 SL 103 TGT 96"):
        client.post("/api/intelligence/manual", json={"text": text})
    now += timedelta(minutes=20)
    a, b = client.get("/api/intelligence").json()["rows"]
    assert a["conflict"] == "Manual" and a["status"] == "Review" and b["expired"]
