"""Execution and accounting regression tests. No broker or system clock is used."""

import math

import pytest
from pydantic import ValidationError

from app.analytics import metrics
from app.engine import (
    Account,
    RiskConfig,
    levels,
    new_account,
    order,
    process,
    reconcile,
    summary,
)
from app.signals import EntryConfig

# These baseline scenarios exercise the original two-percent demo stop.
ZERO_COSTS = {
    "brokerage_bps": 0,
    "expenses_bps": 0,
    "slippage_bps": 0,
    "stop_pct": 2,
    "cost_model": "flat",
}
RISK = RiskConfig(**ZERO_COSTS)
ENTRY = EntryConfig()
SETUP = {"price": 100, "pivot": 100, "status": "Near breakout", "score": 90}


def bar(price=100, time="2026-04-02T09:20", **changes):
    return {
        "open": price,
        "high": price,
        "low": price,
        "close": price,
        "time": time,
        "volume": 1_000_000,
        "spread": 0,
        "rvol": 2,
        **changes,
    }


def buy(a, risk=RISK, qty=100, symbol="SBIN", candle=None, **kwargs):
    return order(a, symbol, "BUY", qty, candle or bar(), SETUP, risk, **kwargs)


@pytest.mark.parametrize("pct", [0.5, 1, 2, 3])
def test_fixed_stops_and_target(pct):
    assert levels(100, {}, RiskConfig(stop_pct=pct)) == {
        "stop": 100 - pct,
        "target": 106,
    }


def test_technical_stops_and_missing_data():
    assert levels(100, {"atr": 2}, RiskConfig(stop_mode="atr"))["stop"] == 96
    assert levels(100, {"swing_low": 94}, RiskConfig(stop_mode="swing"))["stop"] == 94
    a = new_account(RISK)
    assert buy(a, RiskConfig(stop_mode="swing"))["status"] == "Rejected"
    assert not a.positions


@pytest.mark.parametrize(
    "changes",
    [
        {"capital": math.nan},
        {"capital": math.inf},
        {"risk_pct": 0},
        {"max_positions": -1},
        {"slippage_bps": -0.1},
        {"unexpected": 1},
    ],
)
def test_configuration_validation(changes):
    with pytest.raises(ValidationError):
        RiskConfig(**changes)


@pytest.mark.parametrize("qty", [0, 1.5, -1, True])
def test_invalid_quantity_cannot_change_balance(qty):
    a = new_account(RISK)
    with pytest.raises(ValueError):
        buy(a, qty=qty)
    assert not a.orders and a.cash == a.capital


def test_ioc_and_partial_liquidity_prevent_overselling_or_double_consumption():
    a = new_account(RISK)
    quote = bar(volume=1000)
    assert buy(a, limit=99.99, candle=quote)["status"] == "Unfilled"
    item = buy(a, candle=quote)
    assert (item["status"], item["filled"], item["qty"]) == ("Partial", 50, 100)
    assert order(a, "SBIN", "SELL", 51, quote, {}, RISK)["status"] == "Rejected"
    assert order(a, "SBIN", "SELL", 50, quote, {}, RISK)["status"] == "Unfilled"
    assert a.positions[0]["qty"] == 50
    assert a.cash == a.capital - 5000
    assert reconcile(a)["ok"]


def test_retries_are_idempotent_including_partial_exit_and_after_restart():
    a = new_account(RISK)
    item = buy(a, client_id="buy-key")
    assert item == buy(a, client_id="buy-key")
    with pytest.raises(ValueError, match="already used"):
        buy(a, qty=90, client_id="buy-key")
    assert "Already holding" in buy(a)["reason"]
    p = order(a, "SBIN", "SELL", 30, bar(), {}, RISK, client_id="sell-key")
    a = Account.model_validate_json(a.model_dump_json())
    assert p == order(a, "SBIN", "SELL", 30, bar(), {}, RISK, client_id="sell-key")
    assert a.positions[0]["qty"] == 70
    assert reconcile(a)["ok"]


def test_reentry_rejected_until_next_session():
    a = new_account(RISK)
    buy(a)
    order(a, "SBIN", "SELL", None, bar(), {}, RISK)
    assert "re-entry" in buy(a)["reason"]
    assert buy(a, candle=bar(time="2026-04-06T09:20"))["status"] == "Filled"
    assert a.day_trades == 1


@pytest.mark.parametrize(
    ("settings", "reason"),
    [
        ({"max_positions": 1}, "simultaneous"),
        ({"max_daily_trades": 1}, "Daily trade"),
        ({"max_exposure_pct": 1}, "exposure"),
    ],
)
def test_account_limits(settings, reason):
    risk = RiskConfig(**settings, **ZERO_COSTS)
    a = new_account(risk)
    assert buy(a, risk)["status"] == "Filled"
    assert reason in buy(a, risk, symbol="ABC")["reason"]
    assert a.day_trades == 1


def test_cash_and_per_trade_controls_apply_to_manual_orders():
    risk = RiskConfig(capital=10_000, **ZERO_COSTS)
    a = new_account(risk)
    assert "cash" in buy(a, risk, qty=101)["reason"]
    assert "Capital per trade" in buy(a, risk, qty=21)["reason"]
    assert buy(a, risk, qty=None)["filled"] == 20
    assert a.cash == 8000
    assert reconcile(a)["ok"]


def test_risk_sizing_accounts_for_two_sided_costs():
    risk = RiskConfig(risk_pct=0.1, **ZERO_COSTS)
    a = new_account(risk)
    assert "Risk budget" in buy(a, risk, qty=501)["reason"]
    assert buy(a, risk, qty=None)["filled"] == 500
    costs = RiskConfig(risk_pct=0.1, stop_pct=2)
    assert 0 < buy(new_account(costs), costs, qty=None)["filled"] < 500


def test_halt_blocks_entry_preserves_exits_and_stops():
    a = new_account(RISK)
    buy(a)
    a.halted = True
    assert "halt" in buy(a, symbol="HAL")["reason"]
    assert order(a, "SBIN", "SELL", 20, bar(), {}, RISK)["filled"] == 20
    process(a, {"SBIN": bar(97, "2026-04-02T09:25")}, {}, RISK, ENTRY)
    assert a.trades[0]["reason"] == "Stop-loss"
    assert not a.positions


def test_gap_stop_can_fill_far_below_stop_and_freezes_entries_even_after_price_recovery():
    risk = RiskConfig(max_daily_loss_pct=0.1, slippage_bps=10)
    a = new_account(risk)
    buy(a, risk)
    process(
        a, {"SBIN": bar(80, "2026-04-06T09:20", high=101, close=101)}, {}, risk, ENTRY
    )
    assert a.trades[0]["exit"] == 79.92
    assert summary(a, risk)["day_pnl"] < -2000
    assert (
        "Daily loss"
        in buy(a, risk, symbol="LT", candle=bar(time="2026-04-06T11:00"))["reason"]
    )
    assert len([e for e in a.events if e["kind"] == "loss_limit"]) == 1
    assert buy(a, risk, symbol="LT", candle=bar(time="2026-04-07T09:20"))["filled"]
    assert reconcile(a)["ok"]


def test_cooldown_uses_simulated_time():
    a = new_account(RISK)
    buy(a)
    order(a, "SBIN", "SELL", None, bar(99), {}, RISK)
    assert (
        "cooldown"
        in buy(a, symbol="HAL", candle=bar(time="2026-04-02T09:49"))["reason"]
    )
    assert buy(a, symbol="HAL", candle=bar(time="2026-04-02T09:50"))["filled"]


def test_unfilled_stop_keeps_attempting_exit_even_after_price_recovers():
    a = new_account(RISK)
    buy(a)
    process(a, {"SBIN": bar(94, "2026-04-02T09:25", volume=0)}, {}, RISK, ENTRY)
    assert a.positions[0]["pending_exit"] == "Stop-loss"
    process(a, {"SBIN": bar(99, "2026-04-02T09:30")}, {}, RISK, ENTRY)
    assert not a.positions
    assert a.trades[0]["exit"] == 99 and a.trades[0]["pnl"] == -100


def test_trailing_stop_can_only_ratchet_up():
    risk = RiskConfig(trailing_pct=1, **ZERO_COSTS)
    a = new_account(risk)
    buy(a, risk)
    for i, quote in enumerate((102, 101.5)):
        process(a, {"SBIN": bar(quote, f"2026-04-02T09:{25 + 5 * i}")}, {}, risk, ENTRY)
        assert a.positions[0]["stop"] == 100.98
    process(a, {"SBIN": bar(100, "2026-04-02T09:35")}, {}, risk, ENTRY)
    assert a.trades[0]["reason"] == "Stop-loss"


def test_breakeven_activation_and_close():
    a = new_account(RISK)
    buy(a)
    process(a, {"SBIN": bar(102.1, "2026-04-02T09:25")}, {}, RISK, ENTRY)
    assert a.positions[0]["stop"] == 100
    process(a, {"SBIN": bar(100, "2026-04-02T09:30")}, {}, RISK, ENTRY)
    assert a.realized == 0 and not a.positions


def test_partial_profit_and_target_count_one_net_closed_round_trip():
    risk = RiskConfig()
    a = new_account(risk)
    buy(a, risk, qty=101)
    process(a, {"SBIN": bar(104, "2026-04-02T09:25")}, {}, risk, ENTRY)
    assert a.positions[0]["qty"] == 51 and a.positions[0]["partial"]
    assert metrics(a, risk)["trades"] == 0
    assert reconcile(a)["ok"]
    process(a, {"SBIN": bar(107, "2026-04-02T09:30")}, {}, risk, ENTRY)
    assert not a.positions
    assert [t["reason"] for t in a.trades] == ["Target", "Partial profit"]
    assert metrics(a, risk)["trades"] == 1 and metrics(a, risk)["win_rate_pct"] == 100
    assert sum(t["fees"] for t in a.trades) == pytest.approx(a.fees)
    assert a.realized == round(a.cash - a.capital, 2)
    assert reconcile(a)["ok"]
    a.cash += 0.01
    assert not reconcile(a)["ok"]


def test_signal_priority_dedup_and_universe_allocation():
    risk = RiskConfig(max_positions=1, **ZERO_COSTS)
    a = new_account(risk)
    quotes = {name: bar(100.4) for name in ["ABC", "DEF", "GHI"]}
    setups = {
        name: {**SETUP, "score": score}
        for name, score in zip(quotes, [60, 90, 80], strict=True)
    }
    for _ in range(2):
        process(a, quotes, setups, risk, ENTRY, allowed={"ABC", "GHI"})
    assert a.positions[0]["symbol"] == "GHI"
    assert len(a.orders) == 2
    assert {s["symbol"]: s["status"] for s in a.signals} == {
        "ABC": "Rejected",
        "DEF": "Active",
        "GHI": "Filled",
    }


@pytest.mark.parametrize(
    ("mode", "expected"), [("advance", 100.2), ("realtime", 100.7), ("close", None)]
)
def test_entry_modes_use_only_observed_path_and_no_pre_entry_stop(mode, expected):
    a = new_account(RISK)
    quote = bar(100, low=80, high=100.7, close=100.1, path="OLHC")
    process(a, {"SBIN": quote}, {"SBIN": SETUP}, RISK, EntryConfig(mode=mode))
    if expected:
        assert a.positions[0]["entry"] == expected
        assert len(a.trades) == 0
    else:
        assert not a.signals and not a.orders


def test_reverse_path_applies_same_bar_stop_and_flags_failed_breakout():
    a = new_account(RISK)
    quote = bar(100, low=97, high=100.7, close=100.5, path="OHLC")
    process(a, {"SBIN": quote}, {"SBIN": SETUP}, RISK, ENTRY)
    assert a.trades[0]["reason"] == "Stop-loss"
    assert a.signals[0]["status"] == "Failed"
    assert len(a.signals) == 1


def test_without_auto_signal_expires_and_never_trades():
    a = new_account(RISK)
    a.auto = False
    process(a, {"SBIN": bar(100.4)}, {"SBIN": SETUP}, RISK, ENTRY)
    assert a.signals[0]["status"] == "Active"
    process(a, {"SBIN": bar(100.4, "2026-04-02T09:35")}, {"SBIN": SETUP}, RISK, ENTRY)
    assert a.signals[0]["status"] == "Expired" and not a.orders
    assert len(a.signals) == 1


def test_explicit_reporting_includes_drawdown_monthly_returns_sharpe_and_outcomes():
    a = new_account(RISK)
    a.equity_curve = [
        {"time": "2025-01-01", "equity": 1_000_000},
        {"time": "2025-01-31", "equity": 1_200_000},
        {"time": "2025-02-28", "equity": 900_000},
        {"time": "2026-01-01", "equity": 1_100_000},
    ]
    a.trades = [
        {"position_id": str(i), "closed": True, "pnl": pnl}
        for i, pnl in enumerate([20, -10, -5, 40])
    ]
    m = metrics(a, RISK)
    assert (
        m["max_drawdown_pct"] == 25
        and m["total_return_pct"] == 10
        and m["cagr_pct"] == 10
    )
    assert m["monthly_returns"][1]["return_pct"] == -25
    assert m["sharpe"] is not None and m["consecutive_losses"] == 2
    assert m["avg_profit"] == 30 and m["avg_loss"] == -7.5
    assert m["risk_reward"] == 4 and m["profit_factor"] == 4
    assert m["win_rate_pct"] == 50 and m["expectancy"] == 11.25


def test_fee_adjusted_exposure_checked_for_manual_and_automatic_entries():
    risk = RiskConfig(
        capital=10_000,
        max_trade_pct=100,
        max_exposure_pct=50,
        risk_pct=100,
        slippage_bps=0,
        brokerage_bps=100,
        expenses_bps=100,
    )
    account = new_account(risk)
    assert "exposure" in buy(account, risk, qty=50)["reason"]
    assert buy(account, risk, qty=None)["filled"] == 49
    snap = summary(account, risk)
    assert snap["exposure"] <= snap["equity"] * 0.5
    assert "exposure" in buy(account, risk, symbol="HAL", qty=1)["reason"]
    assert reconcile(account)["ok"]


def test_capital_limit_includes_actual_fee_and_spread():
    risk = RiskConfig(
        capital=10_000,
        max_trade_pct=50,
        max_exposure_pct=100,
        risk_pct=100,
        slippage_bps=0,
        brokerage_bps=100,
        expenses_bps=100,
    )
    account = new_account(risk)
    assert "Capital per trade" in buy(account, risk, qty=50)["reason"]
    assert buy(account, risk, qty=None, candle=bar(spread=0.5))["filled"] == 48
    assert account.cash >= 5000
    assert reconcile(account)["ok"]


def test_paise_rounding_and_multiple_holdings_cannot_push_exposure_over_limit():
    risk = RiskConfig(
        capital=1_000.01,
        max_trade_pct=100,
        max_exposure_pct=50,
        risk_pct=100,
        slippage_bps=0,
        brokerage_bps=0.35,
        expenses_bps=0,
    )
    account = new_account(risk)
    assert buy(account, risk, qty=3)["fees"] == 0.01
    # Another 2 shares would bring equity to ₹999.99 and exposure to ₹500.
    assert buy(account, risk, qty=None, symbol="HAL")["filled"] == 1
    assert reconcile(account)["ok"]
