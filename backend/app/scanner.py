"""Causal VCP screening, shared between the scanner and event replay.

A local extremum is *confirmed* only after swing_window subsequent sessions.
Precomputing candidates is safe because no scan can read one before its
confirmation. All other indicators are trailing or use the previous close.
"""

import itertools
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Self

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ScannerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    min_uptrend_pct: float = Field(
        30, ge=0, le=1000, description="Minimum prior uptrend (%)"
    )
    min_rs: float = Field(
        80, ge=0, le=100, description="Relative strength percentile must exceed"
    )
    max_off_high_pct: float = Field(
        25, ge=0, le=100, description="Maximum decline from 52-week high (%)"
    )
    min_traded_value_cr: float = Field(
        5, ge=0, le=100000, description="20-day average turnover (₹ crore)"
    )
    min_contractions: int = Field(
        2, ge=2, le=6, description="Minimum completed contractions"
    )
    max_contractions: int = Field(
        6, ge=2, le=6, description="Maximum completed contractions"
    )
    base_days: int = Field(75, ge=15, le=252, description="Base lookback (sessions)")
    swing_window: int = Field(
        3, ge=1, le=20, description="Swing confirmation radius (sessions)"
    )
    min_depth_pct: float = Field(
        2, ge=0, le=50, description="Ignore pullbacks smaller than (%)"
    )
    max_depth_pct: float = Field(35, ge=1, le=100, description="Maximum pullback (%)")
    max_depth_ratio: float = Field(
        0.85, gt=0, le=1, description="Maximum consecutive depth ratio"
    )
    max_volatility_ratio: float = Field(
        0.9, gt=0, le=2, description="Maximum recent/prior true range ratio"
    )
    max_volume_ratio: float = Field(
        0.75, gt=0, le=2, description="Maximum recent/prior volume ratio"
    )
    near_pct: float = Field(2, ge=0, le=25, description="Near breakout within (%)")
    require_trend: bool = Field(
        True, description="Require rising 200 DMA and aligned 50/150/200 DMAs"
    )
    rising_days: int = Field(
        20, ge=1, le=252, description="Compare 200 DMA over this many sessions"
    )

    @model_validator(mode="after")
    def validate_ranges(self) -> Self:
        if self.min_contractions > self.max_contractions:
            raise ValueError("Minimum contractions exceeds maximum")
        if self.min_depth_pct >= self.max_depth_pct:
            raise ValueError("Minimum depth must be less than maximum")
        if self.base_days < self.swing_window * 2 + 1:
            raise ValueError("Base must fit the swing confirmation window")
        return self


def _mean(values: np.ndarray, days: int) -> list[float]:
    """Leading zeros mark incomplete windows and are never eligible for trades."""
    result = np.zeros_like(values, dtype=float)
    total = np.insert(np.cumsum(values, dtype=float), 0, 0)
    result[days - 1 :] = (total[days:] - total[:-days]) / days
    return result.tolist()


def _ratios(values: np.ndarray, days: int, previous: int) -> list[float]:
    """Recent mean divided by the immediately preceding, disjoint period."""
    recent = np.array(_mean(values, days))
    baseline = np.array(_mean(values, previous))
    result = np.zeros_like(recent)
    np.divide(
        recent[days:], baseline[:-days], out=result[days:], where=baseline[:-days] > 0
    )
    return result.tolist()


@dataclass(slots=True)
class _Evaluation:
    """Hold compact summaries until the cross-sectional ranking step."""

    row: dict
    momentum: float | None
    base_score: float | None


class _Series:
    def __init__(self, symbol: str, bars: list[dict], window: int):
        self.symbol = symbol
        self.bars = bars
        close, high, low, volume = (
            np.array([b[k] for b in bars], dtype=float)
            for k in ("close", "high", "low", "volume")
        )
        if (
            not np.isfinite([close, high, low, volume]).all()
            or (low <= 0).any()
            or (volume < 0).any()
            or (high < close).any()
            or (close < low).any()
            or any(a["time"] >= b["time"] for a, b in itertools.pairwise(bars))
        ):
            raise ValueError(f"Invalid observations for {symbol}")
        self.ma50 = _mean(close, 50)
        self.ma150 = _mean(close, 150)
        self.ma200 = _mean(close, 200)
        self.turnover = _mean(close * volume, 20)
        previous = np.r_[close[:1], close[:-1]]
        true_range = np.maximum(high, previous) - np.minimum(low, previous)
        self.atr = _mean(true_range, 14)
        self.volatility_ratio = _ratios(true_range, 10, 30)
        self.volume_ratio = _ratios(volume, 5, 25)
        self.high = high.tolist()
        self.low = low.tolist()
        self.close = close.tolist()
        self.volume = volume.tolist()
        self.mean_volume = _mean(volume, 20)
        self.peaks: set[int] = set()
        self.swings: list[int] = []
        width = window * 2 + 1
        if len(bars) >= width:
            high_view = np.lib.stride_tricks.sliding_window_view(high, width)
            low_view = np.lib.stride_tricks.sliding_window_view(low, width)
            # The first of tied extrema represents a flat top or bottom.
            self.peaks = set(
                (np.flatnonzero(high_view.argmax(axis=1) == window) + window).tolist()
            )
            lows = set(
                (np.flatnonzero(low_view.argmin(axis=1) == window) + window).tolist()
            )
            self.swings = sorted(self.peaks | lows)

    def momentum(self, i: int) -> float:
        # Average of available quarter, half-year, nine-month and annual returns.
        periods = [n for n in (63, 126, 189, 252) if i >= n]
        return (
            sum(self.close[i] / self.close[i - n] - 1 for n in periods) / len(periods)
            if periods
            else 0
        )

    def contractions(self, i: int, cfg: ScannerConfig) -> tuple[list[dict], int]:
        left = bisect_left(self.swings, i + 1 - cfg.base_days)
        right = bisect_right(self.swings, i - cfg.swing_window)
        swings = self.swings[left:right]
        # The highest confirmed resistance starts the base. Keep the most
        # extreme price when two consecutive swing points are of the same kind.
        peaks = [j for j in swings if j in self.peaks]
        if not peaks:
            return [], i
        first = max(peaks, key=self.high.__getitem__)
        extrema = []
        for j in swings:
            if j < first:
                continue
            peak = j in self.peaks
            if extrema and (extrema[-1] in self.peaks) == peak:
                if (peak and self.high[j] >= self.high[extrema[-1]]) or (
                    not peak and self.low[j] <= self.low[extrema[-1]]
                ):
                    extrema[-1] = j
            else:
                extrema.append(j)
        contractions = []
        for top, bottom in zip(extrema[::2], extrema[1::2], strict=False):
            depth = 100 * (1 - self.low[bottom] / self.high[top])
            if depth >= cfg.min_depth_pct:
                contractions.append(
                    {
                        "start": self.bars[top]["time"],
                        "end": self.bars[bottom]["time"],
                        "depth": round(depth, 2),
                        "high": self.high[top],
                        "low": self.low[bottom],
                    }
                )
        return contractions, first

    def describe(self, i: int, cfg: ScannerConfig) -> _Evaluation:
        bar = self.bars[i]
        price = self.close[i]
        ma50, ma150, ma200 = self.ma50[i], self.ma150[i], self.ma200[i]
        legs, first = self.contractions(i, cfg)
        pivot = legs[-1]["high"] if legs else 0
        support = legs[-1]["low"] if legs else min(self.low[max(0, i - 19) : i + 1])
        distance = (1 - price / pivot) * 100 if pivot else 0
        high = max(self.high[max(0, i - 251) : i + 1])
        off_high = 100 * (1 - price / high)
        anchor = max(0, first - 126)
        uptrend = 100 * (self.high[first] / min(self.low[anchor : first + 1]) - 1)
        liquid = self.turnover[i] >= cfg.min_traded_value_cr * 10_000_000
        available = i + 1 >= max(200 + cfg.rising_days, 252)
        rising = available and ma200 > self.ma200[i - cfg.rising_days]
        # A breakout's volume surge must not hide dry-up in the preceding base.
        ref = i - 1 if pivot and price > pivot and i else i
        vol_ratio = self.volume_ratio[ref]
        range_ratio = self.volatility_ratio[ref]
        enough = len(legs) >= cfg.min_contractions
        invalid = []
        if len(legs) > cfg.max_contractions:
            invalid.append(f"More than {cfg.max_contractions} contractions")
        if any(leg["depth"] > cfg.max_depth_pct for leg in legs):
            invalid.append(f"Pullback exceeds {cfg.max_depth_pct:g}%")
        if any(
            b["depth"] >= a["depth"] or b["depth"] > a["depth"] * cfg.max_depth_ratio
            for a, b in itertools.pairwise(legs)
        ):
            invalid.append("Successive pullbacks failed to tighten")
        if legs and price < support:
            invalid.append("Price broke below the last swing low")
        failures = []
        if not available:
            failures.append(f"Insufficient history ({i + 1} sessions)")
        if uptrend < cfg.min_uptrend_pct:
            failures.append(
                f"Prior uptrend {uptrend:.1f}% below {cfg.min_uptrend_pct:g}%"
            )
        if cfg.require_trend:
            if price <= max(ma50, ma150, ma200):
                failures.append("Price is not above all three moving averages")
            if not ma50 > ma150 > ma200:
                failures.append("50, 150 and 200 DMAs are out of order")
            if not rising:
                failures.append("200 DMA is not rising")
        if off_high > cfg.max_off_high_pct:
            failures.append(f"{off_high:.1f}% below the 52-week high")
        if not liquid:
            failures.append(
                f"Average turnover below ₹{cfg.min_traded_value_cr:g} crore"
            )
        dry = 0 < vol_ratio <= cfg.max_volume_ratio
        tight = 0 < range_ratio <= cfg.max_volatility_ratio
        # A score is descriptive. Every hard gate must still pass.
        score = sum(
            (
                10 * (uptrend >= cfg.min_uptrend_pct),
                5 * (price > max(ma50, ma150, ma200)),
                5 * (ma50 > ma150 > ma200),
                5 * rising,
                5 * liquid,
                5 * (off_high <= cfg.max_off_high_pct),
                (min(20, len(legs) * 6) if not invalid else 0),
                10 * dry,
                10 * tight,
                (max(0, 10 - abs(distance) * 2) if pivot else 0),
            )
        )
        if failures:
            status, reasons = "Rejected", failures
        elif invalid:
            status, reasons = "Invalidated pattern", invalid
        elif not (enough and dry and tight):
            status, reasons = "Developing VCP", []
            if not enough:
                reasons.append(
                    f"{len(legs)} of {cfg.min_contractions} required contractions"
                )
            if not dry:
                reasons.append(f"Volume dry-up unconfirmed ({vol_ratio:.2f}×)")
            if not tight:
                reasons.append(
                    f"Volatility contraction unconfirmed ({range_ratio:.2f}×)"
                )
        else:
            if distance < 0:
                status = "Breakout detected"
            elif distance <= cfg.near_pct:
                status = "Near breakout"
            else:
                status = "Valid VCP"
            reasons = [
                f"{len(legs)} tightening pullbacks after a {uptrend:.1f}% rally",
                f"Recent volume {vol_ratio:.2f}× and true range {range_ratio:.2f}× prior levels",
                f"Prior close {abs(distance):.2f}% {'above' if distance < 0 else 'below'} pivot",
            ]
        baseline = self.mean_volume[i - 1] if i else 0
        row = {
            "symbol": self.symbol,
            "time": bar["time"],
            "price": price,
            "change": round(100 * (price / self.close[i - 1] - 1), 2) if i else 0,
            "status": status,
            "score": 0,
            "rs": 0,
            "pivot": pivot,
            "distance": round(distance, 2),
            "atr": round(self.atr[i], 2),
            "swing_low": support,
            "traded_value": round(self.turnover[i], 2),
            "liquid": liquid,
            "contractions": legs,
            "reasons": reasons,
            "ma50": round(ma50, 2),
            "ma150": round(ma150, 2),
            "ma200": round(ma200, 2),
            "rvol": round(self.volume[i] / baseline, 3) if baseline > 0 else 0,
            "volume": int(self.volume[i]),
            "volume_ratio": round(vol_ratio, 3),
            "volatility_ratio": round(range_ratio, 3),
            "uptrend": round(uptrend, 2),
            "high52": high,
        }

        return _Evaluation(
            row, self.momentum(i) if i >= 63 else None, score if available else None
        )


def _rank(evaluations: list[_Evaluation], config: ScannerConfig) -> list[dict]:
    ranked = sorted(ev.momentum for ev in evaluations if ev.momentum is not None)
    result = []
    for ev in evaluations:
        row = ev.row
        rs = (
            round(100 * bisect_right(ranked, ev.momentum) / len(ranked), 1)
            if ev.momentum is not None
            else 0
        )
        row["rs"] = rs
        row["score"] = (
            round(ev.base_score + 15 * rs / 100) if ev.base_score is not None else 0
        )
        if rs <= config.min_rs:
            failures = row["reasons"] if row["status"] == "Rejected" else []
            failures.append(f"RS {rs:g} must exceed {config.min_rs:g}")
            row.update(status="Rejected", reasons=failures)
        result.append(row)
    return sorted(result, key=lambda row: (-row["score"], -row["rs"], row["symbol"]))


def scan(history: dict[str, list[dict]], config: ScannerConfig) -> list[dict]:
    """Rank latest observations in a supplied, chronologically sorted universe."""
    return scan_stream(history.items(), config)


def scan_stream(
    history: Iterable[tuple[str, list[dict]]], config: ScannerConfig
) -> list[dict]:
    """Process one symbol's price history at a time, retaining only its summary."""
    evaluations = []
    rejected = []
    for symbol, bars in history:
        if not bars:
            empty = dict.fromkeys(
                (
                    "price",
                    "change",
                    "score",
                    "rs",
                    "pivot",
                    "distance",
                    "atr",
                    "swing_low",
                    "traded_value",
                    "ma50",
                    "ma150",
                    "ma200",
                    "rvol",
                    "volume",
                    "volume_ratio",
                    "volatility_ratio",
                    "uptrend",
                    "high52",
                ),
                0,
            )
            rejected.append(
                {
                    **empty,
                    "symbol": symbol,
                    "time": "",
                    "liquid": False,
                    "status": "Rejected",
                    "reasons": ["No observations"],
                    "contractions": [],
                }
            )
            continue
        series = _Series(symbol, bars, config.swing_window)
        evaluations.append(series.describe(len(bars) - 1, config))

    latest = max((ev.row["time"] for ev in evaluations), default="")
    current = []
    for ev in evaluations:
        if ev.row["time"] != latest:
            ev.row.update(
                status="Rejected",
                score=0,
                reasons=[f"Missing latest session ({latest})"],
            )
            rejected.append(ev.row)
        else:
            current.append(ev)
    return _rank(current, config) + rejected


def timeline(
    history: dict[str, list[dict]],
    config: ScannerConfig,
    *,
    start: str | None = None,
    end: str | None = None,
) -> Iterator[tuple[str, list[dict]]]:
    """Yield each as-of close scan. Dates filtered here never truncate warm-up."""
    by_day = defaultdict(list)
    for symbol, bars in history.items():
        if not bars:
            continue
        series = _Series(symbol, bars, config.swing_window)
        for i, bar in enumerate(bars):
            day = bar["time"]
            if (start is None or day >= start) and (end is None or day <= end):
                by_day[day].append((series, i))
    for day in sorted(by_day):
        yield (
            day,
            _rank([series.describe(i, config) for series, i in by_day[day]], config),
        )
