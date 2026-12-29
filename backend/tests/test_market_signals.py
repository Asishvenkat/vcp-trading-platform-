from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from app.calendar_nse import bar_times, is_open, is_session
from app.signals import EntryConfig, evaluate


def test_nse_exchange_clock_and_holidays():
    assert not is_session(date(2025, 8, 15))
    assert not is_session(date(2026, 6, 13))
    assert is_session(date(2026, 2, 1))  # Sunday budget session
    assert len(bar_times(date(2025, 10, 21))) == 12  # Muhurat
    assert not is_open(datetime(2025, 10, 21, 9, 15))
    assert len(bar_times(date(2026, 6, 12))) == 75
    assert is_open(datetime(2026, 6, 12, 3, 45, tzinfo=UTC))
    assert not is_open(datetime(2026, 6, 12, 10, 0, tzinfo=UTC))


def signal(mode="realtime", closed=True, opening=99, **updates):
    setup = {"status": "Near breakout", "pivot": 100, "price": 99}
    bar = {
        "time": "2026-06-12T10:00",
        "open": 100,
        "high": 101,
        "close": 100.2,
        "volume": 12345,
        "spread": 0.1,
        "rvol": 1.5,
    }
    return evaluate(
        setup,
        bar | updates,
        EntryConfig(mode=mode),
        session_open=opening,
        closed=closed,
    )


def test_confirmation_and_stop_limit():
    assert signal(closed=False)["triggered"]
    assert not signal("close", closed=False)["triggered"]
    assert signal("close")["entry"] == 100.2
    stop = signal("advance", rvol=0.2, close=99)
    assert stop["entry"] == stop["trigger"] == 100.2
    assert stop["limit"] == 101
    assert not signal("advance", open=101.1, high=102)["triggered"]
    assert signal("advance", open=100.6)["entry"] == 100.6


@pytest.mark.parametrize(
    "change",
    [
        {"rvol": 1.49},
        {"volume": 0},
        {"close": 101.01},
        {"spread": 0.26},
        {"opening": 102},
        {"time": "2026-06-12T08:00"},
        {"rvol": float("nan")},
    ],
)
def test_filters(change):
    result = signal(**change)
    assert not result["triggered"] and result["reason"]


@pytest.mark.parametrize(
    "change",
    [
        {"start_time": "10:60"},
        {"start_time": "17:00"},
        {"buffer_pct": 2},
        {"max_distance_pct": -1},
        {"mode": "futures"},
        {"expiry_minutes": 0},
    ],
)
def test_config_guardrails(change):
    with pytest.raises(ValidationError):
        EntryConfig(**change)


def test_stop_limit_ignores_crossing_before_the_entry_window():
    from app.engine import RiskConfig, new_account, process

    risk = RiskConfig()
    setup = {"SBIN": {"status": "Near breakout", "price": 99, "pivot": 100}}
    bar = {
        "time": "2026-06-12T09:20",
        "open": 100,
        "high": 100.45,
        "low": 98,
        "close": 99,
        "path": "OHLC",
        "volume": 100_000,
        "rvol": 2,
        "spread": 0,
    }
    # The high occurred at 09:17. Later marks must not use it as a new trigger.
    for start, expected in [("09:17", True), ("09:18", False)]:
        account = new_account(risk)
        rules = EntryConfig(mode="advance", start_time=start)
        process(account, {"SBIN": bar}, setup, risk, rules)
        assert bool(account.signals) == expected
