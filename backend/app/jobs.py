"""IST wall-clock maintenance, independent of user-controlled simulated time."""

import asyncio
import logging
from contextlib import contextmanager
from datetime import datetime

import httpx
from arq.connections import RedisSettings

from .calendar_nse import IST, is_open, sessions
from .config import Settings
from .db import Store
from .desk import Workspace, bars_count
from .market import demo

logger = logging.getLogger("pivotflow")


def deliver(settings, notifications):
    if not settings.telegram_token or not settings.telegram_chat_id:
        return
    # Only opt-in installations have both values. Never log token-bearing URLs.
    endpoint = (
        "https://api.telegram.org/bot"
        + settings.telegram_token.get_secret_value()
        + "/sendMessage"
    )
    try:
        with httpx.Client(timeout=5) as client:
            for n in notifications:
                response = client.post(
                    endpoint,
                    json={
                        "chat_id": settings.telegram_chat_id,
                        "text": "[Paper simulation] " + n["message"],
                    },
                )
                response.raise_for_status()
    except httpx.HTTPError:
        logger.warning("Telegram unavailable. Alerts remain available in the desk.")


@contextmanager
def change(store, settings):
    outgoing = []
    with store.edit() as desk:
        state = Workspace.model_validate(desk.body)
        previous = state.sequence
        yield state
        desk.body = state.model_dump(mode="json")
        if settings.telegram_token:
            outgoing = [
                n for n in reversed(state.notifications) if int(n["id"][1:]) > previous
            ]
    if outgoing:
        deliver(settings, outgoing)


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
                if settings.fyers_client_id:
                    from .brokers import FyersBroker

                    try:
                        connected = FyersBroker(settings).health()["connected"]
                    except Exception:  # noqa: BLE001 - keep background loop alive and log only generic diagnostics
                        connected = False
                    if not connected:
                        ws.log(
                            "disconnect", "FYERS data session unavailable", notify=True
                        )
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


def advance(store, settings):
    with change(store, settings) as ws:
        if ws.playing and ws.cursor < bars_count():
            ws.advance(ws.speed)


def error(store, settings):
    with change(store, settings) as ws:
        ws.playing = False
        ws.log(
            "error",
            "Background task failed. Replay paused, check service health.",
            notify=True,
        )


async def loop(state):
    last = ""
    while True:
        try:
            now = datetime.now(IST)
            if state.settings.enable_scheduler and last != now.isoformat(
                timespec="minutes"
            ):
                last = now.isoformat(timespec="minutes")
                if state.queue is not None:
                    await state.queue.enqueue_job(
                        "maintenance", last, _job_id="ist:" + last
                    )
                else:
                    await asyncio.to_thread(scheduled, state.store, state.settings, now)
            if state.playing:
                await asyncio.to_thread(advance, state.store, state.settings)
                state.playing = (await asyncio.to_thread(state.store.read)).body[
                    "playing"
                ]
        except Exception:  # noqa: BLE001 - keep background loop alive and log only generic diagnostics
            logger.error("Desk scheduler failed")
            state.playing = False
            try:
                await asyncio.to_thread(error, state.store, state.settings)
            except Exception:  # noqa: BLE001 - keep background loop alive and log only generic diagnostics
                logger.error("Could not persist failure event")
        await asyncio.sleep(1)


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
