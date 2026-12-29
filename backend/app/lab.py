"""Catalog-backed research. Never consult the demo tape."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select

from . import brokers, catalog
from .db import Experiment
from .ingest import Interval, ticker
from .intelligence import audit, clock, rate, transaction

router = APIRouter(prefix="/lab", dependencies=[Depends(rate)])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Window(Strict):
    symbols: list[str] = Field(min_length=1, max_length=40)
    start: date
    end: date
    interval: Interval = "1d"

    @field_validator("symbols")
    @classmethod
    def normalize(cls, values):
        return list(dict.fromkeys(map(ticker, values)))

    @model_validator(mode="after")
    def dates(self):
        if self.start > self.end or self.end > clock().date():
            raise ValueError("Choose an ordered historical range")
        return self


def save(state, kind, body):
    with transaction(state) as (db, h, _):
        row = Experiment(owner=h.owner, kind=kind, stamp=clock().isoformat(), body=body)
        db.add(row)
        db.flush()
        audit(h.data, f"{kind} #{row.id}")
        return row.id


@router.get("/history")
def history(request: Request, offset: int = 0):
    with transaction(request.app.state) as (db, h, _):
        return [
            dict(r._mapping)
            for r in db.execute(
                select(Experiment.id, Experiment.kind, Experiment.stamp)
                .where(Experiment.owner == h.owner)
                .order_by(Experiment.id.desc())
                .offset(max(0, offset))
                .limit(30)
            )
        ]


@router.get("/history/{rid}")
def result(request: Request, rid: int):
    with transaction(request.app.state) as (db, h, _):
        row = db.get(Experiment, rid)
        if not row or row.owner != h.owner:
            raise HTTPException(404, "Unknown study")
        return row.body


@router.post("/sync")
def sync(request: Request, data: Window):
    broker = brokers.FyersBroker(request.app.state.settings)
    lines = ["symbol,time,open,high,low,close,volume"]
    for symbol in data.symbols:
        bars = broker.history(
            symbol,
            str(data.start),
            str(data.end),
            "D" if data.interval == "1d" else "5",
        )
        if not bars:
            raise ValueError("No FYERS history for " + symbol)
        lines.extend(
            symbol
            + ","
            + ",".join(
                str(b[k]) for k in ("time", "open", "high", "low", "close", "volume")
            )
            for b in bars
        )
    summary = catalog._upload(request, "\n".join(lines).encode(), data.interval)
    return {
        "id": save(request.app.state, "FYERS", data.model_dump(mode="json") | summary),
        **summary,
    }


class Profile(Strict):
    symbol: str
    industry: str = Field(max_length=100)
    cap_cr: float = Field(gt=0)
    as_of: date


@router.post("/profile")
def profile(request: Request, data: Profile):
    with transaction(request.app.state) as (db, h, _):
        stock = catalog._instrument(db, data.symbol)
        h.data.setdefault("profiles", {}).setdefault(stock.symbol, {})[
            str(data.as_of)
        ] = data.model_dump(mode="json")
        audit(h.data, "Profile " + stock.symbol)
