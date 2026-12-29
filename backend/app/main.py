"""Same-origin API and static client. There is no network execution endpoint."""

import asyncio
import time
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError
from sqlalchemy import text

from . import auth, backtest, brokers, catalog, engine, feed, jobs
from .calendar_nse import IST
from .config import Settings
from .db import Desk, Store
from .desk import SCHEDULE, Strategy, Workspace, initial
from .market import NAMES, demo


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Playback(Strict):
    action: Literal["play", "pause", "step", "speed", "sample", "empty"]
    count: int = Field(1, ge=1, le=75)
    speed: Literal[1, 2, 5, 10] | None = None


class Controls(Strict):
    halted: bool | None = None
    auto: bool | None = None


class Ticket(Strict):
    symbol: str
    side: Literal["BUY", "SELL"]
    qty: int | None = Field(None, gt=0, le=100_000_000, strict=True)
    limit: float | None = Field(None, gt=0, le=1e9)
    client_id: str = Field(min_length=8, max_length=80, pattern="^[a-zA-Z0-9_-]+$")


class Note(Strict):
    notes: str = Field(max_length=1000)


class FeedRequest(Strict):
    mode: Literal["demo", "live", "replay"]
    symbols: list[str] = Field(default_factory=list, max_length=20)
    session: date | None = Field(None, alias="date")


class Research(Strict):
    source: Literal["demo", "fyers"] = "demo"
    start: date
    end: date
    split: date | None = None
    symbols: list[str] = Field(min_length=1, max_length=2000)
    config: Strategy


def check_symbol(symbol, universe=NAMES):
    if symbol not in universe:
        raise HTTPException(404, "Unknown stock for this feed")


def same_host(request):
    origin = request.headers.get("origin")
    return not origin or (
        urlparse(origin).netloc == request.headers.get("host")
        and urlparse(origin).scheme in ("http", "https")
    )


def create_app(settings: Settings | None = None):
    settings = settings or Settings()
    store = Store(settings.database_url)

    @asynccontextmanager
    async def lifespan(app):
        with store.transaction() as db:
            row = db.get(Desk, 1)
            if not row:
                row = Desk(id=1, revision=1, body=initial().model_dump(mode="json"))
                db.add(row)
            app.state.playing = row.body["playing"]
        app.state.queue = None
        if settings.redis_url:
            connection = RedisSettings.from_dsn(settings.redis_url)
            connection.conn_retries = 1
            try:
                app.state.queue = await create_pool(connection)
            except (OSError, RedisError):
                jobs.logger.warning("Redis unavailable. Using local scheduling.")
        app.state.feed = feed.Feed(app.state)
        app.state.feed.restart(row.body.get("mode") == "live")
        from .telegram_feed import run

        task = asyncio.gather(jobs.loop(app.state), run(app.state))
        try:
            yield
        finally:
            app.state.feed.restart(False)
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            if app.state.queue:
                await app.state.queue.aclose()
            store.engine.dispose()

    app = FastAPI(title="PivotFlow • simulation", lifespan=lifespan)
    app.state.settings = settings
    app.state.started = time.monotonic()
    app.state.heartbeat = {}
    app.state.store = store
    app.state.attempts = auth.Attempts()
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=3)
    app.include_router(auth.router)
    router = APIRouter(prefix="/api", dependencies=[Depends(auth.require)])

    @app.middleware("http")
    async def security(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS") and (
            request.headers.get("x-pivot") != "app" or not same_host(request)
        ):
            return JSONResponse({"detail": "Invalid request origin"}, status_code=403)
        if int(request.headers.get("content-length") or "0") > 40 * 1024 * 1024:
            return JSONResponse({"detail": "Request too large"}, status_code=413)
        res = await call_next(request)
        res.headers.update(
            {
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "Cache-Control": "no-store"
                if request.url.path.startswith("/api")
                else "no-cache",
            }
        )
        return res

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        issue = exc.errors()[0]
        return JSONResponse(
            {"detail": " ".join(str(v) for v in issue["loc"][1:]) + " " + issue["msg"]},
            422,
        )

    @app.exception_handler(ValueError)
    async def domain_error(request, exc):
        return JSONResponse({"detail": str(exc)}, 422)

    @app.get("/api/health")
    def health():
        with store.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        mode = store.read().body.get("mode", "demo")
        return {
            "status": "ok",
            "execution": "paper",
            "market": "synthetic" if mode == "demo" else "fyers-" + mode,
        }

    @router.post("/feed")
    def select_feed(data: FeedRequest):
        today = datetime.now(IST).date()
        if data.mode == "replay" and (not data.session or data.session >= today):
            raise ValueError("Select a completed historical day")
        feed.switch(
            app.state,
            data.mode,
            data.symbols,
            today if data.mode == "live" else data.session,
        )
        return {"mode": data.mode}

    @router.get("/state")
    def state():
        row = store.read()
        return JSONResponse(
            {
                **Workspace.model_validate(row.body).snapshot(),
                "revision": row.revision,
                "user": settings.operator_name,
                "broker": {
                    "connected": getattr(app.state, "fyers_connected", False),
                    "configured": bool(settings.fyers_client_id),
                    "telegram": bool(
                        settings.telegram_token and settings.telegram_chat_id
                    ),
                    "queue": "ARQ" if app.state.queue else "Local",
                },
            }
        )

    @router.get("/stocks/{symbol}")
    def stock(symbol: str):
        w = Workspace.model_validate(store.read().body)
        check_symbol(symbol, w.history)
        history, tape = w.history, w.prices
        return {
            "stock": w.stock(symbol),
            "history": history[symbol],
            "intraday": tape[symbol][: w.cursor],
        }

    @router.post("/watch/{symbol}")
    def watch(symbol: str):
        with jobs.change(store, settings) as w:
            check_symbol(symbol, w.history)
            if symbol in w.watchlist:
                w.watchlist.remove(symbol)
            else:
                w.watchlist.insert(0, symbol)
            w.log("watchlist", f"Updated watchlist · {symbol}", symbol)
            return {"watchlist": w.watchlist}

    @router.post("/scan")
    def scan_now():
        with jobs.change(store, settings) as w:
            return {"eligible": w.rescan()}

    @router.post("/replay")
    def replay(data: Playback):
        with jobs.change(store, settings) as w:
            if w.mode == "live" or (w.mode == "replay" and data.action == "sample"):
                raise ValueError("Switch data sources in Broker settings first")
            if data.speed:
                w.speed = data.speed
            if data.action in ("sample", "empty"):
                w.reset(data.action)
            elif data.action == "step":
                if w.cursor == w.length:
                    raise ValueError("Session complete. Reset to run again.")
                w.playing = False
                w.advance(data.count)
            elif data.action in ("play", "pause"):
                if data.action == "play" and w.cursor == w.length:
                    raise ValueError("Session complete. Reset to run again.")
                w.playing = data.action == "play"
                w.log("replay", "Started replay" if w.playing else "Paused replay")
        app.state.playing = w.playing
        return {"playing": w.playing, "cursor": w.cursor}

    @router.post("/controls")
    def controls(data: Controls):
        with jobs.change(store, settings) as w:
            for k, v in data.model_dump(exclude_none=True).items():
                setattr(w.account, k, v)
                w.log(
                    "risk",
                    f"{k.capitalize()} {'enabled' if v else 'disabled'}",
                    notify=True,
                )
        return {"auto": w.account.auto, "halted": w.account.halted}

    def fill(w: Workspace, data: Ticket):
        check_symbol(data.symbol, w.history)
        if w.mode == "live" and (
            not w.tape[data.symbol]
            or w.feed_status != "FYERS connected"
            or not feed.fresh(w.current(data.symbol)["time"], datetime.now(IST))
            or w.current(data.symbol)["spread"] >= 99
        ):
            raise ValueError("Wait for a fresh NSE quote during market hours")
        quote = w.current(data.symbol)
        if w.mode == "live":
            quote = {
                **quote,
                "time": datetime.now(IST)
                .replace(tzinfo=None)
                .isoformat(timespec="seconds"),
            }
        return brokers.PaperTradingBroker().place_order(
            w.account,
            data.symbol,
            data.side,
            data.qty,
            quote,
            w.setups[data.symbol],
            w.config.risk,
            limit=data.limit,
            client_id=data.client_id,
        )

    @router.post("/orders/preview")
    def preview(data: Ticket):
        """Apply identical checks to a detached ledger. No persisted side effects."""
        w = Workspace.model_validate(store.read().body)
        result = fill(w, data)
        held = next(
            (p for p in w.account.positions if p["symbol"] == data.symbol), None
        )
        return {"order": result, "position": held, "cash": w.account.cash}

    @router.post("/orders")
    def order(data: Ticket):
        with jobs.change(store, settings) as w:
            before = len(w.account.events)
            result = fill(w, data)
            w.collect(before)
            return result

    @router.post("/reconcile")
    def reconcile():
        with jobs.change(store, settings) as w:
            result = engine.reconcile(w.account)
            w.log(
                "audit",
                "Reconciliation passed" if result["ok"] else "Ledger mismatch",
                notify=True,
            )
            return result

    @router.post("/trades/{trade_id}")
    def annotate(trade_id: str, data: Note):
        with jobs.change(store, settings) as w:
            for trade in w.account.trades:
                if trade["id"] == trade_id:
                    trade["notes"] = data.notes
                    w.log("journal", "Updated trade note " + trade_id, trade["symbol"])
                    return trade
            raise HTTPException(404, "Trade not found")

    @router.post("/read")
    def read():
        with jobs.change(store, settings) as w:
            w.unread = 0
        return {"unread": 0}

    @router.post("/config")
    def configure(data: Strategy):
        with jobs.change(store, settings) as w:
            if data.scanner != w.config.scanner:
                w.config.scanner = data.scanner
                w.rescan()
            w.config = data
            w.log("settings", "Updated paper strategy and risk limits")
        return data

    @router.get("/schema")
    def schema():
        return {
            k: v.model_json_schema()["properties"]
            for k, v in Strategy().__dict__.items()
        }

    @router.post("/schedule")
    def configure_schedule(data: dict[str, str]):
        from datetime import time

        if set(data) != set(SCHEDULE) or any(
            len(t) != 5 or time.fromisoformat(t).strftime("%H:%M") != t
            for t in data.values()
        ):
            raise ValueError("Supply one IST clock time per scheduled task")
        if data["start"] >= data["stop"]:
            raise ValueError("Monitoring must start before it stops")
        with jobs.change(store, settings) as w:
            w.schedule = data
            w.log("settings", "Updated session schedule")
        return data

    @router.post("/backtest")
    def research(data: Research):
        tapes = None
        if data.source == "fyers":
            history, tapes = feed.dataset(settings, data.symbols, data.start, data.end)
            feed.delivery_defaults(data.config.risk)
        else:
            for s in data.symbols:
                check_symbol(s)
            history = demo()[0]
        result = backtest.run(
            history,
            data.config.scanner,
            data.config.entry,
            data.config.risk,
            data.start.isoformat(),
            data.end.isoformat(),
            list(history) if tapes is not None else list(dict.fromkeys(data.symbols)),
            tapes=tapes,
            split=data.split.isoformat() if data.split else None,
        )
        with jobs.change(store, settings) as w:
            w.log(
                "research",
                f"Tested {len(data.symbols)} stocks · {data.start} to {data.end}",
            )
        return JSONResponse(result)

    @app.websocket("/api/stream")
    async def stream(ws: WebSocket):
        token = ws.cookies.get(auth.COOKIE)
        if not same_host(ws) or not await asyncio.to_thread(
            auth.signed_in, app.state, token
        ):
            await ws.close(code=1008)
            return
        await ws.accept()
        last = -1
        try:
            while True:
                if not await asyncio.to_thread(auth.signed_in, app.state, token):
                    await ws.close(code=1008)
                    return
                row = await asyncio.to_thread(store.read)
                if row.revision != last:
                    last = row.revision
                    w = Workspace.model_validate(row.body)
                    await ws.send_json(
                        {
                            "revision": last,
                            "time": w.now,
                            "quotes": {s: w.current(s)["close"] for s in w.history},
                        }
                    )
                try:
                    await asyncio.wait_for(
                        ws.receive_text(), timeout=0.65 if row.body["playing"] else 2
                    )
                except TimeoutError:
                    pass
        except WebSocketDisconnect:
            pass

    from .intelligence import router as intelligence_router

    router.include_router(intelligence_router)
    from . import (
        archive,  # noqa: F401
        reporting,  # noqa: F401
        research_jobs,  # noqa: F401
        studies,  # noqa: F401
    )
    from .lab import router as lab_router

    router.include_router(lab_router)
    app.include_router(router)
    app.include_router(catalog.router, dependencies=[Depends(auth.require)])
    app.include_router(brokers.router, dependencies=[Depends(auth.require)])
    app.include_router(brokers.ws_router)
    static = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True))
    return app


app = create_app()
