"""NSE fee estimates, observed market events and deferred IOC settlement."""

import pytest

from app.engine import (
    Account,
    RiskConfig,
    cost_breakdown,
    legacy_risk,
    new_account,
    order,
    process,
    reconcile,
    summary,
)
from app.signals import EntryConfig

SETUP = {"SBIN": {"price": 100, "pivot": 100, "status": "Near breakout", "score": 90}}
ENTRY = EntryConfig()
RISK = RiskConfig(slippage_bps=0)


def tick(price, clock="09:17:10", day="2026-06-12", **overrides):
    return {
        "source": "fyers",
        "tick": True,
        "closed": False,
        "time": day + "T" + clock,
        "bar_time": day + "T09:20",
        "session_open": 100,
        "open": 100,
        "high": max(100, price),
        "low": min(100, price),
        "close": price,
        "rvol": 2,
        "spread": 0,
        "volume": 200_000,
        **overrides,
    }


def test_delivery_order_charges_and_rounding():
    assert RISK.stop_pct == 0.5 and RISK.cost_model == "delivery"
    # 1000 shares at ₹100. Capped brokerage and GST on the taxable charges.
    costs = cost_breakdown(100, 1000, "BUY", RISK)
    assert costs == {
        "brokerage": 20,
        "stt": 100,
        "exchange": 2.97,
        "sebi": 0.10,
        "stamp": 15,
        "gst": 4.15,
        "dp": 0,
        "other": 0,
        "spread": 0,
        "slippage": 0,
    }
    assert sum(costs.values()) == pytest.approx(142.22)
    sale = cost_breakdown(100, 1000, "SELL", RISK)
    assert sale["stamp"] == 0 and sale["dp"] == 12.5
    assert sale["gst"] == 6.40 and sum(sale.values()) == pytest.approx(141.97)
    small = cost_breakdown(100, 5, "BUY", RISK)
    assert small["stt"] == 1 and small["stamp"] == 0.08 and small["brokerage"] == 1.50
    changed = RiskConfig(brokerage_cap=5, stamp_bps=0, stt_bps=5, gst_pct=0)
    custom = cost_breakdown(100, 1000, "BUY", changed)
    assert custom["brokerage"] == 5 and custom["stt"] == 50
    assert not custom["gst"] and not custom["stamp"]


def test_legacy_desks_retain_flat_assumptions():
    assert legacy_risk().stop_pct == 2
    saved = legacy_risk().model_dump(exclude={"cost_model"})
    old = RiskConfig.model_validate(saved)
    assert old.cost_model == "flat"
    assert sum(cost_breakdown(100, 1000, "BUY", old).values()) == 150


def test_slippage_and_spread_in_price_only_and_same_session_no_dp():
    risk = RiskConfig(slippage_bps=5)
    account = new_account(risk)
    quote = tick(100, spread=0.2)
    buy = order(account, "SBIN", "BUY", 100, quote, {}, risk)
    sell = order(account, "SBIN", "SELL", 100, quote, {}, risk)
    assert buy["price"] == 100.15 and sell["price"] == 99.85
    assert sell["costs"]["dp"] == 0
    stats = summary(account, risk)
    assert stats["costs"]["slippage"] == 10 and stats["costs"]["spread"] == 20
    assert stats["total_cost"] == round(stats["fees"] + 30, 2)
    assert account.realized == -stats["total_cost"]
    assert reconcile(account)["ok"]


def test_overnight_partial_debits_once_per_day_and_costs_reconcile():
    account = new_account(RISK)
    order(account, "SBIN", "BUY", 101, tick(100), {}, RISK)
    for i, (day, qty, dp) in enumerate(
        [("2026-06-15", 27, 12.5), ("2026-06-15", 38, 0), ("2026-06-16", 36, 12.5)]
    ):
        account = Account.model_validate_json(account.model_dump_json())
        sale = order(account, "SBIN", "SELL", qty, tick(101 + i, day=day), {}, RISK)
        assert sale["costs"]["dp"] == dp
        assert reconcile(account)["ok"]
    assert not account.positions
    totals = summary(account, RISK)["costs"]
    for key, value in totals.items():
        assert round(sum(t["costs"][key] for t in account.trades), 2) == value


def test_same_second_live_ticks_use_only_observed_prices():
    account = new_account(RISK)
    for price in (100.1, 100.4):
        process(account, {"SBIN": tick(price, high=110, low=93)}, SETUP, RISK, ENTRY)
    assert len(account.positions) == 1 and not account.trades
    assert account.positions[0]["stop"] == round(100.4 * 0.995, 2)
    process(account, {"SBIN": tick(99.3)}, SETUP, RISK, ENTRY)
    assert len(account.trades) == 1 and account.trades[0]["exit"] == 99.3
    assert account.trades[0]["reason"] == "Stop-loss"
    assert len(account.signals) == 1 and reconcile(account)["ok"]


def test_close_signal_uses_previous_volume_and_current_execution_price():
    account = new_account(RISK)
    entry = EntryConfig(mode="close")
    previous = tick(100.35, "09:19:59")
    process(account, {"SBIN": previous}, SETUP, RISK, entry)
    assert not account.orders
    current = tick(
        100.62, "09:20:01", rvol=0.2, bar_time="2026-06-12T09:25", closed_bar=previous
    )
    process(account, {"SBIN": current}, SETUP, RISK, entry)
    assert account.signals[0]["entry"] == 100.35
    assert account.signals[0]["rvol"] == 2
    assert (
        account.orders[0]["price"] == 100.62
        and account.orders[0]["time"] == current["time"]
    )


def test_delayed_entry_waits_for_first_eligible_print_after_restart():
    risk = RiskConfig(execution_delay_ms=1500, slippage_bps=0)
    account = new_account(risk)
    process(account, {"SBIN": tick(100.25)}, SETUP, risk, ENTRY)
    assert account.orders[0]["status"] == "Pending" and not account.positions
    account = Account.model_validate_json(account.model_dump_json())
    process(account, {"SBIN": tick(100.33, "09:17:11")}, SETUP, risk, ENTRY)
    process(account, {"HAL": tick(109, "09:17:12")}, SETUP, risk, ENTRY)
    assert account.cash == risk.capital and not account.positions
    process(account, {"SBIN": tick(100.55, "09:17:13")}, SETUP, risk, ENTRY)
    assert len(account.orders) == 1 and account.orders[0]["status"] == "Filled"
    assert (
        account.orders[0]["price"] == 100.55 and account.orders[0]["delay_ms"] == 3000
    )
    assert account.signals[0]["status"] == "Filled" and not account.pending
    process(account, {"SBIN": tick(99, "09:17:14")}, SETUP, risk, ENTRY)
    assert account.positions and account.orders[0]["status"] == "Pending"
    process(account, {"SBIN": tick(96, "09:17:16")}, SETUP, risk, ENTRY)
    assert account.trades[0]["exit"] == 96 and reconcile(account)["ok"]


@pytest.mark.parametrize(
    "condition", ["expired", "dropped", "halted", "gap", "new_day", "disabled"]
)
def test_delayed_strategy_entries_can_fail_before_execution(condition):
    risk = RiskConfig(execution_delay_ms=500)
    account = new_account(risk)
    process(account, {"SBIN": tick(100.4)}, SETUP, risk, ENTRY)
    account.halted = condition == "halted"
    account.auto = condition != "disabled"
    check = {
        "expired": tick(100.4, "09:32:10"),
        "dropped": tick(99, "09:17:11"),
        "gap": tick(103, "09:17:11"),
        "new_day": tick(99, day="2026-06-15"),
    }.get(condition, tick(100.4, "09:17:11"))
    process(account, {"SBIN": check}, SETUP, risk, ENTRY)
    assert account.orders[0]["status"] == "Unfilled"
    assert (
        not account.positions and not account.pending and account.cash == risk.capital
    )


def test_pending_manual_entry_idempotent_and_revalidated():
    risk = RiskConfig(execution_delay_ms=2000, capital=10_000)
    account = new_account(risk)
    for _ in range(2):
        result = order(
            account, "SBIN", "BUY", 19, tick(100), {}, risk, client_id="client-key"
        )
        assert result["status"] == "Pending"
    assert len(account.orders) == 1
    process(account, {"SBIN": tick(120, "09:17:12")}, {}, risk, ENTRY)
    assert not account.positions and account.orders[0]["status"] == "Rejected"
    assert "Capital" in account.orders[0]["reason"]


def test_fyers_history_uses_close_and_cannot_reuse_prior_high_or_low():
    account = new_account(RISK)
    candle = tick(100.35, "09:20", tick=False, closed=True, high=108, low=90)
    process(account, {"SBIN": candle}, SETUP, RISK, ENTRY)
    assert account.positions[0]["entry"] == 100.35 and not account.trades
    later = tick(104, "09:25", tick=False, closed=True, high=110, low=96)
    process(account, {"SBIN": later}, SETUP, RISK, ENTRY)
    assert (
        account.trades[0]["reason"] == "Stop-loss" and account.trades[0]["exit"] == 96
    )
