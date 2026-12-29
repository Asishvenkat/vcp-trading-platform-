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
