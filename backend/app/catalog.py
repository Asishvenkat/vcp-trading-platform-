"""Operator-owned market history. Completely isolated from the demo ledger."""

from datetime import date, datetime, timedelta
from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .calendar_nse import IST
from .db import Candle, Instrument
from .ingest import (
    MAX_BYTES,
    Adjustment,
    Interval,
    adjusted,
    apply_action,
    csv_records,
    quality,
    ticker,
)
from .scanner import ScannerConfig, scan_stream

router = APIRouter(prefix="/api/catalog", tags=["Imported market data"])


async def _payload(request: Request) -> bytes:
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "text/csv"
    ):
        raise HTTPException(415, "Use Content-Type text/csv")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "CSV exceeds 8 MiB")
        body.extend(chunk)
    return bytes(body)


CSV = Annotated[bytes, Depends(_payload)]


def _instrument(db: Session, symbol: str, *, edit: bool = False) -> Instrument:
    try:
        instrument = db.get(Instrument, ticker(symbol), with_for_update=edit)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not instrument:
        raise HTTPException(404, "Unknown instrument")
    return instrument


def _upload(request: Request, body: bytes, interval: Interval | None) -> dict:
    try:
        rows, summary = csv_records(body, interval=interval)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    store = request.app.state.store
    with store.transaction() as db:
        if interval:
            known = set(db.scalars(select(Instrument.symbol)))
            unknown = sorted({v["symbol"] for v in rows} - known)
            if unknown:
                raise HTTPException(422, f"Import instrument {unknown[0]} first")
        table = (Candle if interval else Instrument).__table__
        statement = (sqlite_insert if store.sqlite else pg_insert)(table)
        fields = ["data"] if interval else ["name", "sector"]
        upsert = statement.on_conflict_do_update(
            index_elements=list(table.primary_key),
            set_={field: statement.excluded[field] for field in fields},
        )
        db.execute(upsert, rows)
    return summary


@router.post("/universe")
def import_universe(request: Request, body: CSV):
    """Upload a UTF-8 text/csv body with symbol, name and optional sector."""
    return _upload(request, body, None)


@router.post("/candles")
def import_candles(request: Request, body: CSV, interval: Interval = "1d"):
    """Upload symbol,time,open,high,low,close,volume as UTF-8 text/csv."""
    return _upload(request, body, interval)


@router.get("")
def inventory(
    request: Request,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    with Session(request.app.state.store.engine) as db:
        total = db.scalar(select(func.count()).select_from(Instrument))
        query = (
            select(Instrument).order_by(Instrument.symbol).offset(offset).limit(limit)
        )
        items = {
            row.symbol: {
                "symbol": row.symbol,
                "name": row.name,
                "sector": row.sector,
                "actions": row.actions,
                "intervals": {},
            }
            for row in db.scalars(query)
        }
        counts = (
            select(
                Candle.symbol, Candle.resolution, func.count(), func.max(Candle.stamp)
            )
            .where(Candle.symbol.in_(list(items)))
            .group_by(Candle.symbol, Candle.resolution)
        )
        for symbol, interval, count, last in db.execute(counts):
            items[symbol]["intervals"][interval] = {"count": count, "latest": last}
        return {"total": total, "items": list(items.values())}


@router.post("/adjust")
def adjust(request: Request, change: Adjustment):
    with request.app.state.store.transaction() as db:
        stock = _instrument(db, change.symbol, edit=True)
        try:
            stock.actions = apply_action(stock.actions, change)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"symbol": stock.symbol, "actions": stock.actions}


def _range(start: date | None, end: date | None):
    today = datetime.now(IST).date()
    end = end or today
    if end > today or (start and (start > end or start.year < 1900)) or end.year < 1900:
        raise HTTPException(
            422, "Use an ordered historical date range from 1900 onwards"
        )
    return end


@router.get("/{symbol}/candles")
def candles(
    request: Request,
    symbol: str,
    interval: Interval = "1d",
    start: date | None = None,
    end: date | None = None,
    raw: bool = False,
    limit: int = Query(500, ge=1, le=5000),
):
    end = _range(start, end)
    with Session(request.app.state.store.engine) as db:
        stock = _instrument(db, symbol)
        query = (
            select(Candle.stamp, Candle.data)
            .where(
                Candle.symbol == stock.symbol,
                Candle.resolution == interval,
                Candle.stamp >= (start or date.min).isoformat(),
                Candle.stamp <= end.isoformat() + "T23:59",
            )
            .order_by(Candle.stamp.desc())
            .limit(limit)
        )
        return [
            adjusted(stamp, values, {} if raw else stock.actions, end.isoformat())
            for stamp, values in db.execute(query)
        ][::-1]


@router.get("/{symbol}/quality")
def diagnostics(
    request: Request,
    symbol: str,
    interval: Interval = "1d",
    start: date | None = None,
    end: date | None = None,
):
    end = _range(start, end)
    start = start or end - timedelta(days=29)
    if (end - start).days > (366 if interval == "5m" else 7305):
        raise HTTPException(422, "Range exceeds 1 year intraday or 20 years daily")
    with Session(request.app.state.store.engine) as db:
        stock = _instrument(db, symbol)
        query = select(Candle.stamp).where(
            Candle.symbol == stock.symbol,
            Candle.resolution == interval,
            Candle.stamp >= start.isoformat(),
            Candle.stamp <= end.isoformat() + "T23:59",
        )
        return quality(set(db.scalars(query)), start, end, interval, datetime.now(IST))


@router.post("/scan")
def screen(request: Request, config: ScannerConfig, as_of: date | None = None):
    """Rank imported daily history through as_of. Does not change watchlists or place orders."""
    cutoff = _range(None, as_of).isoformat()
    # Keep only the observations needed for the longest trailing calculation.
    trailing = max(253, config.rising_days + 200, config.base_days + 126)
    ranked = (
        select(
            Candle.symbol,
            Candle.stamp,
            Candle.data,
            func.row_number()
            .over(partition_by=Candle.symbol, order_by=Candle.stamp.desc())
            .label("n"),
        )
        .where(Candle.resolution == "1d", Candle.stamp <= cutoff)
        .subquery()
    )
    query = (
        select(ranked.c.symbol, ranked.c.stamp, ranked.c.data)
        .where(ranked.c.n <= trailing)
        .order_by(ranked.c.symbol, ranked.c.stamp)
        .execution_options(yield_per=2048)
    )
    with Session(request.app.state.store.engine) as db:
        actions = dict(db.execute(select(Instrument.symbol, Instrument.actions)).all())

        def histories():
            for symbol, group in groupby(db.execute(query), key=lambda row: row[0]):
                factors = actions.pop(symbol)
                yield (
                    symbol,
                    [
                        adjusted(stamp, data, factors, cutoff)
                        for _, stamp, data in group
                    ],
                )
            for symbol in actions:
                yield symbol, []

        return scan_stream(histories(), config)
