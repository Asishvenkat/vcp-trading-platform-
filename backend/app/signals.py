"""Decision for a single observable quote or completed candle.

The engine records, expires and deduplicates signals. This module does not
mutate the account, fetch data or assume the execution price is guaranteed.
"""

import math
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

_CLOCK = r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"


class EntryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    mode: Literal["advance", "realtime", "close"] = "realtime"
    buffer_pct: float = Field(
        0.2, ge=0, le=20, description="Buy trigger above pivot (%)"
    )
    min_rvol: float = Field(
        1.5, ge=0, le=100, description="Same-time relative volume (×)"
    )
    max_distance_pct: float = Field(
        1, ge=0, le=30, description="Upper price limit above pivot (%)"
    )
    max_gap_pct: float = Field(
        3, ge=0, le=100, description="Maximum opening gap up (%)"
    )
    max_spread_pct: float = Field(
        0.25, ge=0, le=10, description="Maximum bid-ask spread (%)"
    )
    start_time: str = Field(
        "09:15", pattern=_CLOCK, description="First entry time (IST)"
    )
    end_time: str = Field("15:30", pattern=_CLOCK, description="Last entry time (IST)")
    expiry_minutes: int = Field(
        15, ge=1, le=375, description="Signal lifetime (minutes)"
    )

    @model_validator(mode="after")
    def validate_limits(self) -> Self:
        if self.buffer_pct > self.max_distance_pct:
            raise ValueError("Entry buffer must fit inside the price limit")
        if self.start_time >= self.end_time:
            raise ValueError("Entry start must precede entry end")
        return self


def evaluate(
    setup: dict,
    bar: dict,
    config: EntryConfig,
    *,
    session_open: float,
    closed: bool = True,
) -> dict:
    """Apply one entry rule to a known setup and the information available now.

    'close' on a partial candle is the current tick. 'high' on a partial
    candle must only include prints observed through that tick. An advance
    order may trigger and still fail to fill, e.g. due to a gap over its cap.
    """
    pivot = setup.get("pivot", 0)
    if not math.isfinite(pivot) or pivot <= 0:
        pivot = 0
    trigger = round(pivot * (1 + config.buffer_pct / 100), 6)
    limit = round(pivot * (1 + config.max_distance_pct / 100), 6)

    def decision(reason: str, price: float = 0.0) -> dict:
        return {
            "triggered": price > 0,
            "reason": reason,
            "entry": price,
            "trigger": trigger,
            "limit": limit,
        }

    if not pivot or setup.get("status") not in {"Valid VCP", "Near breakout"}:
        return decision("No active VCP setup")
    timestamp = bar["time"]
    if (
        len(timestamp) > 10
        and not config.start_time <= timestamp[11:16] <= config.end_time
    ):
        return decision("Outside entry hours")
    if config.mode == "close" and not closed:
        return decision("Awaiting five-minute close")
    if not all(
        math.isfinite(v) and v > 0 for v in (session_open, bar["close"], bar["open"])
    ):
        return decision("Invalid price")
    previous = setup.get("price", 0)
    if previous > 0 and session_open > previous * (1 + config.max_gap_pct / 100):
        return decision("Opening gap exceeds limit")
    if not setup.get("liquid", True) or bar.get("volume", 0) <= 0:
        return decision("Insufficient liquidity")
    if not 0 <= bar.get("spread", math.inf) <= config.max_spread_pct:
        return decision("Spread exceeds limit or is unavailable")

    if config.mode == "advance":
        # For individual prints the running high may predate the entry
        # window. Only replay the high when handed a whole OHLC candle.
        observed = bar["close"] if "bar_time" in bar else bar.get("high", bar["close"])
        if not math.isfinite(observed) or observed < trigger:
            return decision("Stop trigger not reached")
        price = max(trigger, bar["open"])
    else:
        price = bar["close"]
        if price < trigger:
            return decision("Price below trigger")
        rvol = bar.get("rvol", 0)
        if not math.isfinite(rvol) or rvol < config.min_rvol:
            return decision("Relative volume below threshold")
    if price > limit:
        return decision("Breakout exceeds price limit")
    return decision(
        "Stop-limit triggered"
        if config.mode == "advance"
        else "Price and volume confirmed",
        price,
    )
