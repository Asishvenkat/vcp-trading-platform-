from datetime import date, datetime

import pytest

from app.calendar_nse import IST
from app.ingest import csv_records, quality
from app.market import demo
from app.scanner import ScannerConfig, scan

ROOT = "/api/catalog"
UNIVERSE = "SYMBOL,NAME OF COMPANY,SERIES\nRELIANCE,Reliance Industries,EQ\nACME,Acme Industrial,BE\n"
HEAD = "symbol,time,open,high,low,close,volume\n"


def upload(client, path, body):
    return client.post(
        ROOT + path, content=body, headers={"content-type": "text/csv; charset=utf-8"}
    )


def test_universe_size_auth_and_conflicts(client):
    assert client.post(ROOT + "/universe", content=b"x").status_code == 415
    assert upload(client, "/universe", UNIVERSE).json() == {
        "accepted": 1,
        "duplicates": 0,
        "skipped": 1,
    }
    table = "symbol,name\n" + "".join(f"S{i},Company {i}\n" for i in range(2050))
    assert upload(client, "/universe", table + "S3,Other\n").status_code == 422
    assert client.get(ROOT).json()["total"] == 1
    assert upload(client, "/universe", table).json()["accepted"] == 2050
    inventory = client.get(ROOT + "?offset=2000").json()
    assert inventory["total"] == 2051 and len(inventory["items"]) == 51
    assert len(client.post(ROOT + "/scan", json={}).json()) == 2051
    client.post("/api/auth/logout")
    assert client.get(ROOT).status_code == 401
    assert upload(client, "/universe", table).status_code == 401


def test_import_incremental_and_atomic(client):
    before = client.get("/api/stocks/RELIANCE").json()
    assert upload(client, "/universe", UNIVERSE).status_code == 200
    first = "RELIANCE,2025-08-13,101,110,98,108,999999\n"
    second = "NSE:RELIANCE-EQ,2025-08-14,107,110,99,101,1111111\n"
    data = HEAD + first + second + second
    assert upload(client, "/candles", data).json() == {
        "accepted": 2,
        "skipped": 0,
        "duplicates": 1,
    }
    assert upload(client, "/candles", data).status_code == 200
    assert (
        upload(
            client,
            "/candles",
            HEAD
            + first.replace("108", "109")
            + second.replace("NSE:RELIANCE-EQ", "UNKNOWN"),
        ).status_code
        == 422
    )
    assert client.get(ROOT + "/RELIANCE/candles").json()[0]["close"] == 108
    assert (
        upload(client, "/candles", HEAD + first.replace("108", "109")).status_code
        == 200
    )
    observed = client.get(ROOT + "/RELIANCE/candles").json()
    assert len(observed) == 2
    assert observed[0]["close"] == 109
    assert client.get(ROOT).json()["items"][0]["intervals"]["1d"] == {
        "latest": "2025-08-14",
        "count": 2,
    }
    quality = client.get(
        ROOT + "/RELIANCE/quality?start=2025-08-13&end=2025-08-18"
    ).json()
    assert quality["expected"] == 3
    assert quality["missing"] == ["2025-08-18"] and quality["stale"]
    assert client.get("/api/stocks/RELIANCE").json() == before


def test_intraday_quality_and_corporate_action_history(client):
    upload(client, "/universe", UNIVERSE)
    row = "RELIANCE,2025-05-02T09:20,100,108,95,100,45000\n"
    assert (
        upload(
            client, "/candles?interval=5m", HEAD + row + row.replace("09:20", "15:30")
        ).json()["accepted"]
        == 2
    )
    result = client.get(
        ROOT + "/RELIANCE/quality?interval=5m&start=2025-05-02&end=2025-05-02"
    ).json()
    assert not result["stale"] and result["missing_count"] == 73
    assert result["missing"][0].endswith("09:25")
    change = {
        "symbol": "reliance",
        "ex_date": "2025-05-05",
        "price_factor": 0.5,
        "volume_factor": 2,
    }
    for _ in range(2):
        assert client.post(ROOT + "/adjust", json=change).status_code == 200
    assert upload(client, "/universe", UNIVERSE).status_code == 200
    endpoint = ROOT + "/RELIANCE/candles?interval=5m"
    assert client.get(endpoint + "&raw=true").json()[0]["close"] == 100
    assert client.get(endpoint + "&end=2025-05-02").json()[0]["close"] == 100
    assert client.get(endpoint + "&end=2025-05-05").json()[0]["close"] == 50
    assert client.get(endpoint).json()[0]["volume"] == 90000
    assert (
        client.post(
            ROOT + "/adjust", json={**change, "price_factor": 1, "volume_factor": 1}
        ).json()["actions"]
        == {}
    )
    assert client.get(endpoint).json()[0]["close"] == 100
    assert (
        client.post(ROOT + "/adjust", json={**change, "price_factor": -1}).status_code
        == 422
    )
    assert client.get(ROOT + "/UNKNOWN/quality").status_code == 404


def test_scan_imported_daily_history_prefix_matches_scanner(client):
    upload(client, "/universe", UNIVERSE)
    bars = demo()[0]["RELIANCE"][:290]
    data = HEAD + "".join(
        f"RELIANCE,{b['time']},{b['open']},{b['high']},{b['low']},{b['close']},{b['volume']}\n"
        for b in bars
    )
    assert upload(client, "/candles?interval=1d", data).status_code == 200
    day = bars[264]["time"]
    rows = client.post(ROOT + f"/scan?as_of={day}", json={}).json()
    assert rows == scan({"RELIANCE": bars[:265]}, ScannerConfig())
    assert rows[0]["time"] == day
    assert client.post(ROOT + "/scan", json={"min_contractions": 7}).status_code == 422


@pytest.mark.parametrize(
    "row",
    [
        "RELIANCE,2025-08-15,101,110,98,105,10",  # NSE holiday
        "RELIANCE,2025-08-14,101,110,98,115,10",
        "RELIANCE,2025-08-14,101,110,98,105,-10",
        "RELIANCE,2025-08-14,101,nan,98,105,10",
        "RELIANCE,2025-08-18,101,110,98,105,10",  # incomplete
        "RELIANCE,2025-08-18T09:15,101,110,98,105,10",
        "RELIANCE,2025-08-18T09:25,101,110,98,105,10",
    ],
)
def test_invalid_and_incomplete_bars(row):
    now = datetime(2025, 8, 18, 9, 21, tzinfo=IST)
    with pytest.raises(ValueError):
        csv_records(
            (HEAD + row).encode(), interval="5m" if "T09" in row else "1d", now=now
        )
    report = quality(set(), date(2025, 8, 18), date(2025, 8, 18), "5m", now)
    assert report["missing"] == ["2025-08-18T09:20"]
