"""Construct example journal via historical paper fills, never fabricated balances."""

from .engine import legacy_risk, mark_equity, new_account, order, process
from .market import DEMO_DATE, demo
from .signals import EntryConfig


def sample_account():
    history, _ = demo()
    risk, entry = legacy_risk(stop_pct=3, breakeven_at_pct=0), EntryConfig()
    account = new_account(risk)
    for i in range(-128, 0):
        bars = {s: h[i] for s, h in history.items()}
        process(account, bars, {}, risk, entry)
        # Illustrative rotation of liquid names on observed trailing momentum.
        if i < -6:
            if i % 12 == 0:
                for p in list(account.positions):
                    s = p["symbol"]
                    order(
                        account,
                        s,
                        "SELL",
                        None,
                        bars[s],
                        {},
                        risk,
                        source="Example",
                        reason="Rotation",
                    )
            held = {p["symbol"] for p in account.positions}
            ranked = sorted(
                history,
                key=lambda s: bars[s]["close"] / history[s][i - 21]["close"],
                reverse=True,
            )
            for s in [s for s in ranked if s not in held | account.blocked][
                : max(0, 3 - len(held))
            ]:
                if not account.day_locked:
                    order(
                        account,
                        s,
                        "BUY",
                        int(123000 / bars[s]["close"]),
                        bars[s],
                        {},
                        risk,
                        source="Example",
                        reason="Rotation",
                    )
        elif i == -6:
            for p in list(account.positions):
                s = p["symbol"]
                order(
                    account,
                    s,
                    "SELL",
                    None,
                    bars[s],
                    {},
                    risk,
                    source="Example",
                    reason="Rotation",
                )
        elif i == -1:
            for s, qty in [("BHARTIARTL", 75), ("ICICIBANK", 80)]:
                order(
                    account,
                    s,
                    "BUY",
                    qty,
                    bars[s],
                    {},
                    legacy_risk(),
                    source="Example",
                    reason="Overnight",
                )
        mark_equity(account, next(iter(bars.values()))["time"])
    mark_equity(account, DEMO_DATE + "T09:15")
    return account
