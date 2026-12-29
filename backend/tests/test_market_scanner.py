import json
from collections import Counter

import pytest
from pydantic import ValidationError

from app.market import demo
from app.scanner import ScannerConfig, scan, timeline
from app.signals import EntryConfig, evaluate


@pytest.fixture(scope="module")
def rows():
    history, _ = demo()
    return {row["symbol"]: row for row in scan(history, ScannerConfig())}


def test_scan_has_explanations_and_independent_gates(rows):
    assert len(rows) == len(demo()[0])
    assert set(Counter(item["status"] for item in rows.values())) == {
        "Rejected",
        "Developing VCP",
        "Valid VCP",
        "Near breakout",
        "Breakout detected",
        "Invalidated pattern",
    }
    for item in rows.values():
        assert item["reasons"]
        assert 0 <= item["score"] <= 100
        if item["status"] != "Rejected":
            assert item["price"] > item["ma50"] > item["ma150"] > item["ma200"]
            assert item["rs"] > 80
            assert item["uptrend"] >= 30
            assert item["price"] >= 0.75 * item["high52"]
            assert item["traded_value"] >= 50_000_000
    assert rows["M&M"]["status"] == "Invalidated pattern"
    assert rows["BAJFINANCE"]["status"] == "Developing VCP"
    assert rows["SHRIRAMFIN"]["status"] == "Breakout detected"
    assert rows["SBIN"]["status"] == "Valid VCP"
    assert not rows["BPCL"]["liquid"]


def test_numeric_indicators_and_thresholds(rows):
    history, _ = demo()
    bars = history["RELIANCE"]
    row = rows["RELIANCE"]
    legs = row["contractions"]
    assert row["status"] == "Near breakout"
    assert len(legs) == 3
    assert 25 > legs[0]["depth"] > legs[1]["depth"] > legs[2]["depth"] > 2
    assert row["pivot"] == legs[-1]["high"]
    assert row["swing_low"] == legs[-1]["low"]
    assert row["volume_ratio"] < 0.75 and row["volatility_ratio"] < 0.9
    for n in (50, 150, 200):
        assert row[f"ma{n}"] == round(sum(b["close"] for b in bars[-n:]) / n, 2)
    assert row["distance"] == round(100 * (1 - row["price"] / row["pivot"]), 2)
    assert (
        scan({"RELIANCE": bars}, ScannerConfig(min_rs=100))[0]["status"] == "Rejected"
    )
    assert (
        scan({"RELIANCE": bars}, ScannerConfig(max_depth_ratio=0.3))[0]["status"]
        == "Invalidated pattern"
    )
    assert (
        scan({"RELIANCE": bars}, ScannerConfig(min_contractions=4))[0]["status"]
        == "Developing VCP"
    )


def test_prefix_only_swings_ranks_and_prices():
    history = {
        s: b for s, b in demo()[0].items() if s in {"RELIANCE", "LT", "TCS", "ITC"}
    }
    days = [b["time"] for b in history["LT"]]
    # Include the bars that confirm each extremum plus the preceding days.
    cfg = ScannerConfig()
    for day, full in timeline(history, cfg, start=days[-62], end=days[-1]):
        prefix = {s: b[: days.index(day) + 1] for s, b in history.items()}
        assert full == scan(prefix, cfg)
        for row in full:
            for leg in row["contractions"]:
                assert days.index(leg["end"]) + cfg.swing_window <= days.index(day)


def test_empty_sparse_and_stale_inputs_are_never_tradable():
    bars = demo()[0]["INFY"]
    rows = scan({"A": [], "B": bars[-1:], "C": bars[:-1]}, ScannerConfig())
    assert len(rows) == 3
    assert all(
        row["status"] == "Rejected" and row["reasons"] and not row["score"]
        for row in rows
    )
    json.dumps(rows, allow_nan=False)
    with pytest.raises(ValueError):
        scan({"A": [*bars, bars[-1]]}, ScannerConfig())


def test_replay_path_exercises_all_entry_modes(rows):
    replay = demo()[1]

    def enters(symbol, mode):
        bars = replay[symbol]
        cfg = EntryConfig(mode=mode)
        return any(
            evaluate(rows[symbol], bar, cfg, session_open=bars[0]["open"])["triggered"]
            for bar in bars
        )

    for mode in ("advance", "realtime", "close"):
        assert enters("RELIANCE", mode)
        assert enters("HDFCBANK", mode)
        assert not enters("TCS", mode)
        assert not enters("LT", mode)
    assert enters("TATAMOTORS", "advance")
    assert not enters("TATAMOTORS", "realtime")


@pytest.mark.parametrize(
    "config",
    [
        {"min_contractions": 5, "max_contractions": 4},
        {"min_contractions": 1},
        {"max_depth_ratio": 1.5},
        {"min_traded_value_cr": -1},
        {"max_depth_pct": 2, "min_depth_pct": 3},
    ],
)
def test_threshold_validation(config):
    with pytest.raises(ValidationError):
        ScannerConfig(**config)
