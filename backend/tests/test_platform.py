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
