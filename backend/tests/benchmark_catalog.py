"""Optional local import and scan exercise for 2,050 symbols in a scratch DB.

Run from backend with PYTHONPATH=. .venv/bin/python tests/benchmark_catalog.py
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.market import demo


def exercise(client: TestClient, count: int) -> None:
    def upload(path: str, body: str) -> int:
        response = client.post(
            "/api/catalog/" + path, content=body, headers={"Content-Type": "text/csv"}
        )
        response.raise_for_status()
        return response.json()["accepted"]

    names = [f"N{i}" for i in range(count)]
    symbols = "symbol,name\n" + "".join(f"{s},Company {s}\n" for s in names)
    if upload("universe", symbols) != count:
        raise RuntimeError("Unexpected universe size")
    dataset = [
        [
            f"{b['time']},{b['open']},{b['high']},{b['low']},{b['close']},{b['volume']}\n"
            for b in bars[-253:]
        ]
        for bars in demo()[0].values()
    ]
    start = perf_counter()
    accepted = 0
    for i in range(0, count, 150):
        body = "symbol,time,open,high,low,close,volume\n" + "".join(
            f"{symbol},{line}"
            for j, symbol in enumerate(names[i : i + 150])
            for line in dataset[(i + j) % len(dataset)]
        )
        accepted += upload("candles", body)
    if accepted != 253 * count:
        raise RuntimeError("Missing candles")
    print(f"Imported {accepted:,} candles in {perf_counter() - start:.2f} seconds")
    start = perf_counter()
    response = client.post("/api/catalog/scan", json={})
    response.raise_for_status()
    rows = response.json()
    if len(rows) != count or not all(r["reasons"] for r in rows):
        raise RuntimeError("Incomplete scan")
    print(f"Scanned {len(rows):,} symbols in {perf_counter() - start:.2f} seconds")


if __name__ == "__main__":
    with TemporaryDirectory(dir=Path.cwd()) as tmp:
        settings = Settings(
            _env_file=None,
            database_url="sqlite:///" + str(Path(tmp) / "catalog.sqlite"),
            enable_scheduler=False,
            redis_url="",
            password_hash=None,
            secure_cookie=False,
            fyers_access_token=None,
            fyers_secret=None,
            telegram_token=None,
        )
        app = create_app(settings)
        Base.metadata.create_all(app.state.store.engine)
        with TestClient(app) as client:
            client.headers.update({"X-Pivot": "app"})
            client.post("/api/auth/login", json={"demo": True}).raise_for_status()
            exercise(client, 2050)
