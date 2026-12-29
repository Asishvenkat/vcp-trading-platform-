"""Single web-process account reader. No Telegram credentials in HTTP or SQL."""

import asyncio
import json
import logging
import time
from datetime import datetime

from cryptography.fernet import Fernet
from telethon import TelegramClient, errors
from telethon.sessions import StringSession

from .calendar_nse import IST
from .intelligence import audit, ingest, mark, notify, transaction
from .jobs import deliver

log = logging.getLogger("pivotflow")


def connect(settings):
    blob = Fernet(settings.session_key.get_secret_value()).decrypt(
        settings.telegram_session.get_secret_value().encode()
    )
    api_id, api_hash, session = json.loads(blob)
    return TelegramClient(
        StringSession(session),
        api_id,
        api_hash,
        receive_updates=False,
        flood_sleep_threshold=0,
    )


def status(state, dialogs=None):
    with transaction(state) as (_, h, _w):
        d = h.data
        previous = d["connection"]
        if dialogs is None:
            if d["connection"] != "Disconnected":
                notify(d, "Disconnected", "Telegram")
            d["connection"] = "Disconnected"
        else:
            d.update(connection="Connected", dialogs=dialogs)
        if previous != d["connection"]:
            audit(d, d["connection"])
        return [
            k
            for k, v in d["sources"].items()
            if v["state"] == "Enabled" and k in d["dialogs"]
        ]


def checkpoint(state, source):
    with transaction(state) as (_, h, _w):
        d = h.data
        ids = [
            int(k.split(":")[1])
            for k, v in d["messages"].items()
            if v["source"] == source and not v.get("deleted")
        ]
        pref = d["sources"].get(source, {})
        return pref.get("since"), sorted(ids)[-50:], d.get("cursor", {}).get(source, 0)


def deleted(state, source, mid):
    with transaction(state) as (_, h, _w):
        key = f"{source}:{mid}"
        if key in h.data["messages"]:
            h.data["messages"][key]["deleted"] = True
            audit(h.data, "Deleted " + key)


async def poll(state, client, source, entity):
    since, ids, cursor = await asyncio.to_thread(checkpoint, state, source)
    if not since:
        return

    async def accept(m):
        if m and m.raw_text and m.date.astimezone(IST) >= datetime.fromisoformat(since):
            await asyncio.to_thread(
                ingest,
                state,
                source,
                m.id,
                m.raw_text[:4096],
                m.date.astimezone(IST),
                bool(m.edit_date),
            )

    if ids:
        messages = await client.get_messages(entity, ids=ids)
        for mid, m in zip(ids, messages):
            if m is None:
                await asyncio.to_thread(deleted, state, source, mid)
            elif m.edit_date:
                await accept(m)
    async for message in client.iter_messages(
        entity,
        min_id=cursor,
        offset_date=None if cursor else datetime.fromisoformat(since),
        reverse=True,
        limit=100,
    ):
        await accept(message)
        cursor = max(message.id, cursor)
    with transaction(state) as (_, hub, _w):
        hub.data.setdefault("cursor", {})[source] = cursor


async def monitor(state):
    if not state.settings.telegram_session:
        return
    delay = 5
    while True:
        client = None
        flooded = False
        try:
            state.reconnect = False
            client = connect(state.settings)
            await client.connect()
            if not await client.is_user_authorized():
                raise ValueError("Session expired")
            while not state.reconnect:
                dialogs = {
                    str(d.id): d
                    async for d in client.iter_dialogs()
                    if d.is_channel or d.is_group
                }
                selected = await asyncio.to_thread(
                    status, state, {k: d.name for k, d in dialogs.items()}
                )
                for k in selected:
                    try:
                        await poll(state, client, k, dialogs[k].entity)
                    except errors.FloodWaitError:
                        raise
                    except (errors.RPCError, ValueError):
                        with transaction(state) as (_, hub, _w):
                            notify(hub.data, "Error", "Unable to read " + k)
                delay = 5
                await asyncio.sleep(10)
        except errors.FloodWaitError as e:
            flooded = True
            delay = e.seconds + 1
        except Exception:  # noqa: BLE001
            log.warning('{"event":"telegram_disconnected"}')
            delay = min(300, delay * 2)
        finally:
            if client:
                await client.disconnect()
        await asyncio.to_thread(status, state)
        for _ in range(delay):
            if state.reconnect and not flooded:
                break
            await asyncio.sleep(1)


def send(state):
    if not state.settings.telegram_token or not state.settings.telegram_chat_id:
        return
    with transaction(state) as (_, h, _w):
        msg = next(
            (
                x
                for x in reversed(h.data["outbox"])
                if x["status"] == "Pending" and x["next"] <= time.time()
            ),
            None,
        )
        if not msg:
            return
        msg["attempts"] += 1
        msg["next"] = time.time() + max(30, 2 ** msg["attempts"])
    ok = deliver(state.settings, [msg])
    with transaction(state) as (_, h, _w):
        item = next(x for x in h.data["outbox"] if x["id"] == msg["id"])
        if ok or item["attempts"] >= 5:
            item["status"] = "Delivered" if ok else "Failed"


async def periodic(state, fn, seconds):
    while True:
        try:
            await asyncio.to_thread(fn, state)
            state.heartbeat[fn.__name__] = datetime.now(IST).isoformat()
        except Exception:  # noqa: BLE001
            log.error('{"event":"signal_job_failed"}')
            with transaction(state) as (_, h, _w):
                h.data["failures"] = h.data.get("failures", 0) + 1
                notify(h.data, "Error", fn.__name__)
        await asyncio.sleep(seconds)


async def run(state):
    from .lab import settle, watch_prices
    from .research_jobs import research

    if state.settings.enable_scheduler:
        await asyncio.gather(
            periodic(state, settle, 5),
            periodic(state, research, 60),
            periodic(state, watch_prices, 60),
            monitor(state),
            periodic(state, mark, 15),
            periodic(state, send, 2),
        )
