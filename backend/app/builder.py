"""Bounded declarative rules. No user-supplied executable expressions."""

from operator import eq, gt, lt
from typing import Literal

from fastapi import Request
from pydantic import Field

from .intelligence import audit, transaction
from .lab import Strict, router

Metric = Literal[
    "open",
    "close",
    "volume",
    "sma",
    "ma50",
    "upper",
    "lower",
    "macd",
    "atr",
    "rsi",
    "adx",
    "turnover",
    "change",
    "vcp",
    "rs",
    "pivot",
    "cap_cr",
]


class Condition(Strict):
    metric: Metric
    frame: Literal["bar", "higher"] = "bar"
    op: Literal[">", "<", "="]
    value: float | Metric


class Group(Strict):
    join: Literal["AND", "OR"] = "AND"
    rules: list[Condition] = Field(min_length=1, max_length=10)


class Strategy(Strict):
    name: str = Field(pattern=r"^[A-Za-z0-9 _-]{1,36}$")
    active: bool = True
    entry: list[Group] = Field(min_length=1, max_length=6)
    exit: list[Group] = Field(min_length=1, max_length=6)
    sector: str = ""
    industry: str = ""
    stop_pct: float = Field(2, ge=0.1, le=50)
    target_pct: float = Field(6, ge=0.1, le=500)


def evaluate(definition, bar):
    def compare(rule):
        b = bar if rule["frame"] == "bar" else bar.get("higher", {})
        left = b.get(rule["metric"])
        right = rule["value"]
        if isinstance(right, str):
            right = b.get(right)
        ok = (
            left is not None
            and right is not None
            and {">": gt, "<": lt, "=": eq}[rule["op"]](left, right)
        )
        evidence.append({**rule, "actual": left, "threshold": right, "passed": ok})
        return ok

    def matches(groups):
        return any(
            (all if g["join"] == "AND" else any)([compare(r) for r in g["rules"]])
            for g in groups
        )

    evidence = []
    enter = matches(definition["entry"])
    leave = matches(definition["exit"])
    for key in ("sector", "industry"):
        if definition[key]:
            ok = bar.get(key) == definition[key]
            enter = enter and ok
            evidence.append(
                {
                    "metric": key,
                    "passed": ok,
                    "actual": bar.get(key),
                    "threshold": definition[key],
                }
            )
    return ("SELL" if leave else "BUY" if enter else ""), evidence


@router.get("/library")
def library(request: Request):
    with transaction(request.app.state, readonly=True) as (_, h, _w):
        return {
            k: h.data.get(k, {})
            for k in ("strategies", "versions", "lists", "schedules", "thresholds")
        }


@router.post("/strategy")
def write(request: Request, item: Strategy, remove: bool = False):
    if item.name == "Momentum":
        raise ValueError("Reserved template name")
    with transaction(request.app.state) as (_, h, _w):
        d = h.data
        versions = d.setdefault("versions", {}).setdefault(item.name, [])
        versions.append({"removed": remove, **item.model_dump()})
        strategies = d.setdefault("strategies", {})
        source = "Strategy " + item.name
        if remove:
            strategies.pop(item.name, None)
            d["sources"].pop(source, None)
        else:
            strategies[item.name] = item.model_dump()
            d["sources"].setdefault(
                source, {"state": "Enabled", "mode": "Alert", "rules": {}}
            )
        audit(d, f"Strategy {item.name} v{len(versions)}")
        return len(versions)
