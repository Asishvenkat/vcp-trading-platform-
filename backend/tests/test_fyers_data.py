"""Offline, authenticated-provider contract tests. No credentials or external calls."""

import secrets
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app import backtest, brokers, fyers_data
from app.calendar_nse import IST, trading_days
from app.engine import RiskConfig
from app.scanner import ScannerConfig
from app.signals import EntryConfig


def candle(stamp, volume, price=100):
    return {
        "time": stamp,
        "open": price,
        "high": price,
        "low": price,
        "close": price,
        "volume": volume,
    }


class RecordedBars:
    provider = "fyers"

    def __init__(self, until="2025-02-04"):
        self.calls = []
        self.until = until

    def history(self, symbol, start, end, resolution):
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        self.calls.append((symbol, start, end, resolution))
        assert (last - first).days < (1095 if resolution == "D" else 60)
        bars = []
        for day in trading_days(first, last):
            when = day.isoformat()
            if when > self.until:
                continue
            if resolution == "D":
                bars.append(candle(when, 20_000))
            else:
                # Deliberately different slots. Pooling them would give the wrong RVOL.
                bars.append(
                    candle(when + "T09:20", 300 if when == "2025-02-03" else 100)
                )
                bars.append(candle(when + "T09:25", 90_000))
        return bars[::-1] + bars[:1]


def test_same_time_rvol_uses_only_previous_observed_sessions_and_chunks():
    broker = RecordedBars()
    history, tapes = fyers_data.load(
        broker, ["NSE:M&M-EQ", "m&m"], "2025-02-03", "2025-04-30"
    )
    assert set(history) == set(tapes) == {"M&M"}
    assert len(history["M&M"]) == fyers_data.WARMUP + 2
    assert len(tapes["M&M"]) == 22
    assert sum(call[-1] == "5" for call in broker.calls) >= 2
    first, second = tapes["M&M"]["2025-02-03"]
    assert first["rvol"] == 3 and second["rvol"] == 1
    assert first["rvol_samples"] == 20
    assert first["session_open"] == 100 and first["source"] == "fyers"
    assert first["spread"] == 0.1
    earlier = fyers_data.load(RecordedBars(), ["M&M"], "2025-02-03", "2025-02-03")[1]
    assert earlier["M&M"]["2025-02-03"] == [first, second]


def test_before_first_live_bar_uses_prior_sessions(monkeypatch):
    class Morning(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2025, 2, 3, 9, 16, tzinfo=tz)

    monkeypatch.setattr(fyers_data, "datetime", Morning)
    history, tapes = fyers_data.load(
        RecordedBars("2025-02-01"), ["SBIN"], "2025-02-03", "2025-02-03"
    )
    assert history["SBIN"][-1]["time"] == "2025-02-01"
    assert len(tapes["SBIN"]) == 20 and "2025-02-03" not in tapes["SBIN"]


def test_bounds_and_missing_market_data_cannot_fall_back_to_demo():
    broker = RecordedBars()
    for symbols, end in [
        (["NSE:BAD"], "2025-01-02"),
        (["SBIN"] * 21, "2025-01-02"),
        (["SBIN"], "2025-06-01"),
    ]:
        with pytest.raises(ValueError):
            fyers_data.load(broker, symbols, "2025-01-01", end)
    assert not broker.calls
    with pytest.raises(brokers.BrokerError, match="read-only"):
        fyers_data.load(brokers.MockBroker(), ["SBIN"], "2025-01-01", "2025-01-02")
    with pytest.raises(brokers.BrokerError, match="five-minute history"):
        fyers_data.load(broker, ["SBIN"], "2025-02-05", "2025-02-05")


def test_sanitized_tick_preserves_day_volume_and_quote_spread():
    raw = {
        "symbol": "NSE:SBIN-EQ",
        "ltp": 100.02,
        "bid_price": 99.95,
        "ask_price": 100.05,
        "exch_feed_time": datetime(2025, 2, 3, 9, 21, 42, tzinfo=IST).timestamp(),
        "vol_traded_today": 123456,
        "open_price": 99.5,
    }
    assert brokers._quote(raw) == {
        "symbol": "SBIN",
        "price": 100.02,
        "bid": 99.95,
        "ask": 100.05,
        "spread": 0.1,
        "volume": 123456,
        "day_open": 99.5,
        "time": "2025-02-03T09:21:42+05:30",
        "simulated": False,
    }
    for change in ({"ask_price": 0}, {"bid_price": 101}, {"ask_price": float("nan")}):
        assert "spread" not in brokers._quote(raw | change)
    with pytest.raises(ValueError):
        brokers._quote(raw | {"vol_traded_today": -1})


def test_grant_bound_cache_returns_copies_and_expires(monkeypatch):
    fake = SimpleNamespace(
        fyers_client_id="instrument",
        password_hash=True,
        fyers_access_token=SecretStr(secrets.token_urlsafe()),
    )
    broker = brokers.FyersBroker(fake)
    clock = [1.0]
    count = []
    start = int(datetime(2025, 2, 3, 9, 15, tzinfo=IST).timestamp())

    def recorded(*args, **kwargs):
        count.append(1)
        return {"candles": [[start, 100, 102, 99, 101, 303]]}

    monkeypatch.setattr(brokers, "_request", recorded)
    monkeypatch.setattr(brokers, "_history_cache", brokers._HistoryCache())
    monkeypatch.setattr(brokers.time, "monotonic", lambda: clock[0])

    def read():
        return broker.history("RELIANCE", "2025-02-03", "2025-02-03", "5")

    read()[0]["close"] = 300
    assert read()[0]["close"] == 101 and len(count) == 1
    fake.fyers_access_token = SecretStr(secrets.token_urlsafe())
    read()
    assert len(count) == 2
    clock[0] += 1801
    read()
    assert len(count) == 3


def test_observed_bar_backtest_never_uses_synthetic_path(monkeypatch):
    profile = {
        "symbol": "SBIN",
        "price": 100,
        "pivot": 100,
        "status": "Near breakout",
        "score": 90,
    }

    def observed(*args, **kwargs):
        yield "2025-02-01", [profile]

    def synthetic(*args, **kwargs):
        pytest.fail("Real historical bars must not use synthesized prices")

    monkeypatch.setattr(backtest, "timeline", observed)
    monkeypatch.setattr(backtest, "intraday", synthetic)
    history, tapes = fyers_data.load(
        RecordedBars(), ["SBIN"], "2025-02-03", "2025-02-04"
    )
    day = tapes["SBIN"]["2025-02-03"]
    day[0].update(open=100, high=100.7, close=100.5, volume=100_000)
    day[1].update(open=100.4, low=97, high=100.4, close=98)
    args = (
        history,
        ScannerConfig(),
        EntryConfig(),
        RiskConfig(stop_pct=0.5),
        "2025-02-03",
        "2025-02-04",
        ["SBIN"],
    )
    result = backtest.run(*args, tapes=tapes)
    assert result["provider"] == "fyers" and "spread" in result["disclosure"]
    assert result["trades"] == 1
    assert result["orders"][-1]["time"] == day[0]["time"]
    assert result["journal"][-1]["reason"] == "Stop-loss"
    with pytest.raises(ValueError, match="intraday"):
        backtest.run(*args, tapes={})
    with pytest.raises(ValueError, match="intraday"):
        backtest.run(*args)
