"""Trading account performance in rupees. All percentage outputs use 1 = 1%."""

from datetime import date
from math import sqrt
from statistics import fmean, stdev


def _ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _outcomes(pnls: list[float]) -> dict:
    """Count one observation per completed round trip, not per partial fill."""
    wins = [v for v in pnls if v > 0]
    losses = [v for v in pnls if v < 0]
    avg_win = fmean(wins) if wins else 0.0
    avg_loss = fmean(losses) if losses else 0.0
    longest = streak = 0
    for value in pnls:
        streak = streak + 1 if value < 0 else 0
        longest = max(longest, streak)
    return {
        "trades": len(pnls),
        "win_rate_pct": round(len(wins) / len(pnls) * 100, 2) if pnls else 0.0,
        "profit_factor": _ratio(sum(wins), abs(sum(losses))),
        "avg_profit": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "expectancy": round(fmean(pnls), 2) if pnls else 0.0,
        "risk_reward": _ratio(avg_win, abs(avg_loss)),
        "consecutive_losses": longest,
    }


def _performance(initial: float, marks: list[tuple[str, float]]) -> dict:
    """Mark to market each observation. Sharpe uses only daily closing marks.

    No risk-free rate is assumed. Ratios with zero denominators, and annual
    growth over windows shorter than one year, are left undefined.
    """
    closes = {}
    months = {}
    curve = []
    high = initial
    max_dd = 0.0
    for timestamp, value in marks:
        high = max(high, value)
        drawdown = (high - value) / high * 100
        max_dd = max(max_dd, drawdown)
        curve.append(
            {
                "time": timestamp,
                "equity": round(value, 2),
                "drawdown_pct": round(drawdown, 4),
            }
        )
        closes[timestamp[:10]] = value
        months[timestamp[:7]] = value

    def period_returns(values):
        previous = initial
        for period, closing in values.items():
            yield period, closing / previous - 1 if previous > 0 else 0.0
            previous = closing

    returns = [r for _, r in period_returns(closes)]
    sharpe = None
    if len(returns) >= 2:
        deviation = stdev(returns)
        if deviation > 1e-12:
            sharpe = round(fmean(returns) * sqrt(252) / deviation, 4)
    final = marks[-1][1] if marks else initial
    cagr = None
    if marks:
        days = (
            date.fromisoformat(marks[-1][0][:10]) - date.fromisoformat(marks[0][0][:10])
        ).days
        if days >= 365 and final >= 0:
            cagr = round(((final / initial) ** (365 / days) - 1) * 100, 4)
    return {
        "total_return_pct": round((final / initial - 1) * 100, 4),
        "cagr_pct": cagr,
        "max_drawdown_pct": round(max_dd, 4),
        "sharpe": sharpe,
        "sortino": _ratio(
            fmean(returns) * sqrt(252), sqrt(fmean(min(r, 0) ** 2 for r in returns))
        )
        if returns
        else None,
        "monthly_returns": [
            {"month": month, "return_pct": round(r * 100, 4)}
            for month, r in period_returns(months)
        ],
        "equity_curve": curve,
    }


def metrics(account, risk) -> dict:
    """Aggregate realized exits by position, and value the open book at the last print."""
    del risk  # use the account's actual opening balance, even if settings have changed
    by_position = {}
    pnls = []
    for trade in reversed(account.trades):
        key = trade["position_id"]
        by_position[key] = by_position.get(key, 0.0) + trade["pnl"]
        if trade["closed"]:
            pnls.append(round(by_position.pop(key), 2))
    marks = [(point["time"], point["equity"]) for point in account.equity_curve]
    return {**_performance(account.capital, marks), **_outcomes(pnls)}
