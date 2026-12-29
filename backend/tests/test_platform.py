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
