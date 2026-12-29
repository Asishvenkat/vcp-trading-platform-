"""Research must never trade an unconfirmed setup or reuse a holdout balance."""

import json

import pytest

from app import backtest
from app.engine import RiskConfig, new_account, process, summary
from app.market import demo
from app.scanner import ScannerConfig
from app.signals import EntryConfig

SCANNER = ScannerConfig()
ENTRY = EntryConfig()
RISK = RiskConfig(brokerage_bps=0, expenses_bps=0, slippage_bps=0, max_positions=1)
DATES = ["2026-04-06", "2026-04-07", "2026-04-08", "2026-04-09"]


def candle(day, value):
    return {
        "time": day,
        "open": value,
        "high": value,
        "low": value,
        "close": value,
        "rvol": 2,
        "volume": 1_000_000,
        "spread": 0,
    }


def setup(symbol):
    return {
        "symbol": symbol,
        "status": "Near breakout",
        "pivot": 100,
        "price": 100,
        "score": 95 if symbol == "B" else 90,
        "swing_low": 96,
        "atr": 1,
    }


@pytest.fixture
def data(monkeypatch):
    def timeline(history, config, *, start, end):
        # First date provides the setup. Day 2 breaks out but loses that setup at the close.
        yield DATES[0], [setup(s) for s in history]
        yield DATES[1], []
        yield DATES[2], []

    def tape(bars, index, symbol):
        assert index == len(bars) - 1  # no subsequent daily bar visible
        return [{**bars[-1], "time": bars[-1]["time"] + "T09:20"}]

    monkeypatch.setattr(backtest, "timeline", timeline)
    monkeypatch.setattr(backtest, "intraday", tape)
    return {
        symbol: [
            candle(d, price)
            for d, price in zip(DATES, [100.5, 100.5, 107, 80], strict=True)
        ]
        for symbol in ["A", "B"]
    }


def test_no_same_day_trades_and_no_end_of_window_liquidation(data):
    one = backtest.run(data, SCANNER, ENTRY, RISK, DATES[0], DATES[0], [])
    assert not one["orders"] and one["summary"]["equity"] == RISK.capital
    two = backtest.run(data, SCANNER, ENTRY, RISK, DATES[0], DATES[1], [])
    assert not two["journal"] and two["positions"][0]["symbol"] == "B"
    assert two["summary"]["exposure"] > 0


def test_portfolio_limit_uses_one_shared_account_and_replay_rules(data):
    research = backtest.run(data, SCANNER, ENTRY, RISK, DATES[1], DATES[2], [])
    assert research["trades"] == 1
    assert {t["symbol"] for t in research["journal"]} == {"B"}
    assert any(
        o["status"] == "Rejected" and o["symbol"] == "A" for o in research["orders"]
    )
    replay = new_account(RISK)
    for i in (1, 2):
        process(
            replay,
            {s: {**bars[i], "time": DATES[i] + "T09:20"} for s, bars in data.items()},
            {s: setup(s) for s in data} if i == 1 else {},
            RISK,
            ENTRY,
        )
    assert research["summary"] == summary(replay, RISK)
    assert research["journal"] == replay.trades
    assert research["orders"] == replay.orders
    assert len(research["equity_curve"]) == 2
    json.dumps(research, allow_nan=False)


def test_holdout_warms_up_without_inheriting_positions_or_earnings(data):
    research = backtest.run(
        data, SCANNER, ENTRY, RISK, DATES[0], DATES[3], ["A"], split=DATES[2]
    )
    assert research["total_return_pct"] > 0 and research["trades"] == 1
    assert research["in_sample"]["trades"] == 0
    assert research["out_of_sample"]["trades"] == 0
    assert research["out_of_sample"]["total_return_pct"] == 0
    assert research["out_of_sample"]["equity_curve"][0]["time"] == DATES[2]
    assert "survivorship bias" in research["disclosure"]


def test_fee_slippage_and_position_sizing_affect_returns(data):
    baseline = backtest.run(data, SCANNER, ENTRY, RISK, DATES[0], DATES[3], ["A"])
    costly = backtest.run(
        data,
        SCANNER,
        ENTRY,
        RiskConfig(capital=200_000, stop_mode="swing"),
        DATES[0],
        DATES[3],
        ["A"],
    )
    assert costly["summary"]["fees"] > 0
    assert costly["summary"]["capital"] == 200_000
    assert costly["journal"][-1]["qty"] < baseline["journal"][-1]["qty"]
    assert costly["total_return_pct"] < baseline["total_return_pct"]


@pytest.mark.parametrize(
    ("start", "end", "split", "symbols"),
    [
        (DATES[0], DATES[2], DATES[0], []),
        (DATES[0], DATES[1], DATES[2], []),
        (DATES[1], DATES[0], None, []),
        (DATES[0], DATES[2], None, ["UNKNOWN"]),
        ("2026-04-04", "2026-04-05", None, []),
        ("invalid", DATES[2], None, []),
    ],
)
def test_bad_range_or_universe_is_not_reported_as_zero_return(
    data, start, end, split, symbols
):
    with pytest.raises(ValueError):
        backtest.run(data, SCANNER, ENTRY, RISK, start, end, symbols, split=split)


def test_actual_scanner_demo_event_and_future_data_invariance():
    history, _ = demo()
    risk = RiskConfig()
    args = (SCANNER, ENTRY, risk, "2026-02-11", "2026-02-13", ["CIPLA"])
    research = backtest.run(history, *args)
    assert research["trades"] >= 1
    assert research["summary"]["fees"] > 0
    truncated = {
        s: [b for b in rows if b["time"] <= "2026-02-13"] for s, rows in history.items()
    }
    assert research == backtest.run(truncated, *args)
    compare = backtest.run(history, SCANNER, EntryConfig(mode="close"), risk, *args[3:])
    assert all(o["time"][15] in "05" for o in compare["orders"] if o["side"] == "BUY")
