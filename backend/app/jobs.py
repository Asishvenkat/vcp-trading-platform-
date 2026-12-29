"""IST wall-clock maintenance, independent of user-controlled simulated time."""

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from datetime import datetime
from http.client import HTTPException
from urllib.request import HTTPRedirectHandler, Request, build_opener

from arq.connections import RedisSettings
from redis.exceptions import RedisError

from .calendar_nse import IST, is_open, sessions
from .config import Settings
from .db import Store
from .desk import Workspace
from .market import demo

logger = logging.getLogger("pivotflow")
# A slow notification endpoint must never hold up live paper exits.
_delivery = ThreadPoolExecutor(max_workers=1, thread_name_prefix="paper-alerts")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def deliver(settings, notifications):
    if not settings.telegram_token or not settings.telegram_chat_id:
        return
    # Only opt-in installations have both values. Never log token-bearing URLs.
    endpoint = (
        "https://api.telegram.org/bot"
        + settings.telegram_token.get_secret_value()
        + "/sendMessage"
    )
    # Telegram puts the credential in the path. Avoid clients that emit
    # request URLs at INFO, and never forward this request to a redirect.
    opener = build_opener(_NoRedirect())
    try:
        for n in notifications:
            payload = json.dumps(
                {
                    "chat_id": settings.telegram_chat_id,
                    "text": "[Paper simulation] " + n["message"],
                }
            ).encode()
            req = Request(
                endpoint, data=payload, headers={"Content-Type": "application/json"}
            )
            with opener.open(req, timeout=5) as response:
                body = json.load(response)
                if not isinstance(body, dict) or not body.get("ok"):
                    raise ValueError("Delivery failed")
        return True
    except (OSError, HTTPException, ValueError):
        logger.warning("Telegram unavailable. Alerts remain available in the desk.")


@contextmanager
def change(store, settings):
    outgoing = []
    with store.edit() as desk:
        state = Workspace.model_validate(desk.body)
        previous = state.sequence
        from .intelligence import replay

        with replay(desk, state, settings):
            yield state
        desk.body = state.model_dump(mode="json")
        if settings.telegram_token:
            outgoing = [
                n for n in reversed(state.notifications) if int(n["id"][1:]) > previous
            ]
    if outgoing:
        _delivery.submit(deliver, settings, outgoing)


def due(now: datetime, ws: Workspace):
    now = now.astimezone(IST)
    windows = sessions(now.date())
    if not windows:
        return []
    minute = now.strftime("%H:%M")
    jobs = [job for job, at in ws.schedule.items() if at == minute]
    if is_open(now):
        if now.minute % 5 == 0:
            jobs.append("candles")
        if now.minute % 15 == 0:
            jobs.append("developing")
    return [j for j in jobs if ws.completed.get(j) != now.isoformat(timespec="minutes")]


def scheduled(store, settings, now: datetime):
    now = now.astimezone(IST)
    if not sessions(now.date()):
        return
    check_broker = False
    with change(store, settings) as ws:
        for job in due(now, ws):
            message = ""
            if job == "health":
                from .engine import reconcile

                message = (
                    "Paper ledger reconciled"
                    if reconcile(ws.account)["ok"]
                    else "Ledger mismatch detected"
                )
                check_broker = bool(settings.fyers_client_id)
            elif job in ("prepare", "watchlist"):
                picks = ws.rescan()
                ws.watchlist = list(dict.fromkeys(ws.watchlist + picks))
                message = f"Refreshed {len(picks)} watchlist candidates"
            elif job in ("start", "stop"):
                ws.monitoring = job == "start" and is_open(now)
                message = (
                    f"Session monitoring {'started' if ws.monitoring else 'stopped'}"
                )
            elif job == "history":
                # Demo source is immutable. Rehydrate the closed-session cache.
                if ws.mode != "demo":
                    ws.log(
                        "schedule",
                        "FYERS history refreshes before the next live session",
                    )
                    ws.completed[job] = now.isoformat(timespec="minutes")
                    continue
                demo.cache_clear()
                history, _ = demo()
                message = f"Reloaded {len(history)} daily histories"
            elif job == "scan":
                ws.rescan()
            elif job == "report":
                ws.report()
            elif job == "developing" and ws.monitoring:
                ws.rescan()
            elif job == "candles" and ws.monitoring:
                # Replay events execute on receipt even when wall time is outside market hours.
                # Re-check current monitor conditions, never resubmit an old bar.
                active = sum(
                    ws.stock(s)["status"] == "Breakout detected" for s in ws.setups
                )
                message = f"Interval review · {active} breakouts on latest paper quotes"
            if message:
                ws.log("schedule", message)
            ws.completed[job] = now.isoformat(timespec="minutes")

    # Never hold the desk write lock across a remote call or its retries.
    if check_broker:
        from .brokers import FyersBroker

        try:
            connected = FyersBroker(settings).health()["connected"]
        except Exception:  # noqa: BLE001 - isolate provider errors without logging credentials
            connected = False
        if not connected:
            with change(store, settings) as ws:
                ws.log("disconnect", "FYERS data session unavailable", notify=True)


def advance(store, settings):
    with change(store, settings) as ws:
        if ws.mode != "live" and ws.playing and ws.cursor < ws.length:
            ws.advance(ws.speed)


def error(store, settings, *, pause=True):
    with change(store, settings) as ws:
        if pause:
            ws.playing = False
        ws.log(
            "error",
            "Replay paused after a failure. Check service health."
            if pause
            else "Scheduled maintenance failed. Check service health.",
            notify=True,
        )


async def dispatch(state, now: datetime):
    """Queue one minute of IST work, with idempotent local fallback."""
    if state.queue is not None:
        minute = now.isoformat(timespec="minutes")
        queue = state.queue
        try:
            async with asyncio.timeout(5):
                await queue.enqueue_job("maintenance", minute, _job_id="ist:" + minute)
            return
        except (RedisError, OSError):
            logger.warning("Redis unavailable. Using local scheduling.")
            state.queue = None
            with suppress(RedisError, OSError):
                async with asyncio.timeout(2):
                    await queue.aclose()
    await asyncio.to_thread(scheduled, state.store, state.settings, now)


async def _clock(state, *, maintenance_only: bool):
    last = ""
    while True:
        try:
            if maintenance_only:
                now = datetime.now(IST)
                if state.settings.enable_scheduler and last != now.isoformat(
                    timespec="minutes"
                ):
                    last = now.isoformat(timespec="minutes")
                    await dispatch(state, now)
            elif state.playing:
                await asyncio.to_thread(advance, state.store, state.settings)
                state.playing = (await asyncio.to_thread(state.store.read)).body[
                    "playing"
                ]
        except Exception:  # noqa: BLE001 - isolate failures without logging provider payloads
            logger.error("Desk scheduler failed")
            if not maintenance_only:
                state.playing = False
            try:
                await asyncio.to_thread(
                    error, state.store, state.settings, pause=not maintenance_only
                )
            except Exception:  # noqa: BLE001 - an unavailable database should not kill the clock
                logger.error("Could not persist failure event")
        await asyncio.sleep(1)


async def loop(state):
    # Slow external health checks should not delay replay or its protective exits.
    await asyncio.gather(
        _clock(state, maintenance_only=True), _clock(state, maintenance_only=False)
    )


async def maintenance(ctx, minute):
    settings = Settings()
    now = datetime.fromisoformat(minute)
    if abs((datetime.now(IST) - now).total_seconds()) > 120:
        return
    store = Store(settings.database_url)
    try:
        await asyncio.to_thread(scheduled, store, settings, now)
    finally:
        store.engine.dispose()


class WorkerSettings:
    functions = (maintenance,)
    redis_settings = RedisSettings.from_dsn(
        Settings().redis_url or "redis://localhost:6379"
    )
    timezone = IST
