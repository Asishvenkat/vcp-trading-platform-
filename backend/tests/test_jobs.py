"""Local scheduler resilience with fake network boundaries."""

import asyncio
import io
import json
import logging
import secrets
from contextlib import contextmanager, suppress
from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from redis.exceptions import ConnectionError as RedisUnavailable

from app import jobs
from app.brokers import FyersBroker
from app.calendar_nse import IST
from app.desk import Workspace


def at(clock):
    return datetime.fromisoformat("2026-06-12T" + clock).replace(tzinfo=IST)


def test_provider_check_runs_after_releasing_desk_and_failure_stays_private(
    client, settings, monkeypatch, caplog
):
    settings.fyers_client_id = "FAKE-100"
    store = client.app.state.store
    edit = store.edit
    writing = False
    observations = []
    marker = secrets.token_urlsafe()

    @contextmanager
    def audited():
        nonlocal writing
        with edit() as desk:
            writing = True
            yield desk
            writing = False

    def failed_status(self):
        observations.append(writing)
        raise RuntimeError(marker)

    monkeypatch.setattr(store, "edit", audited)
    monkeypatch.setattr(FyersBroker, "health", failed_status)
    for _ in range(2):
        jobs.scheduled(store, settings, at("08:45"))
    desk = Workspace.model_validate(store.read().body)
    assert observations == [False]
    assert sum(n["kind"] == "disconnect" for n in desk.notifications) == 1
    assert "health" in desk.completed
    assert marker not in caplog.text + desk.model_dump_json()


@pytest.mark.parametrize("failed", [False, True])
def test_telegram_never_logs_urls_or_forwards_redirects(
    monkeypatch, settings, caplog, failed
):
    marker = secrets.token_urlsafe()
    settings.telegram_token = SecretStr(marker)
    settings.telegram_chat_id = "demo"
    sent = []

    class MockOpener:
        def open(self, request, *, timeout):
            sent.append(request)
            assert timeout == 5
            if failed:
                raise OSError(request.full_url)
            return io.BytesIO(b'{"ok":true}')

    def factory(handler):
        assert (
            handler.redirect_request(
                None, None, 302, "", {}, "https://elsewhere.invalid"
            )
            is None
        )
        return MockOpener()

    monkeypatch.setattr(jobs, "build_opener", factory)
    with caplog.at_level(logging.INFO):
        jobs.deliver(settings, [{"message": "Broker disconnected"}])
    assert len(sent) == 1
    assert json.loads(sent[0].data) == {
        "chat_id": "demo",
        "text": "[Paper simulation] Broker disconnected",
    }
    assert marker not in caplog.text
    assert ("Telegram unavailable" in caplog.text) == failed


def test_unconfigured_notifications_do_not_open_an_http_client(settings, monkeypatch):
    monkeypatch.setattr(
        jobs, "build_opener", lambda _: pytest.fail("Unexpected outbound request")
    )
    jobs.deliver(settings, [{"message": "A simulated fill"}])


def test_queue_outage_executes_local_job_once_and_preserves_playback(client, settings):
    calls = []

    class Down:
        async def enqueue_job(self, *args, **kwargs):
            calls.append("enqueue")
            raise RedisUnavailable()

        async def aclose(self):
            calls.append("closed")

    store = client.app.state.store
    with jobs.change(store, settings) as desk:
        desk.playing = True
    state = SimpleNamespace(queue=Down(), settings=settings, store=store)
    for _ in range(2):
        asyncio.run(jobs.dispatch(state, at("18:00")))
    assert state.queue is None and calls == ["enqueue", "closed"]
    desk = Workspace.model_validate(store.read().body)
    assert desk.playing
    assert sum(n["kind"] == "summary" for n in desk.notifications) == 1


def test_redis_path_enqueues_without_local_duplication(settings):
    calls = []

    class Queue:
        async def enqueue_job(self, name, minute, _job_id):
            calls.append((name, minute, _job_id))

    state = SimpleNamespace(queue=Queue(), settings=settings, store=None)
    asyncio.run(jobs.dispatch(state, at("09:15")))
    assert calls == [
        ("maintenance", "2026-06-12T09:15+05:30", "ist:2026-06-12T09:15+05:30")
    ]


def test_slow_maintenance_does_not_suspend_replay(settings, monkeypatch):
    async def run():
        settings.enable_scheduler = True
        pending = asyncio.Event()
        progressed = asyncio.Event()
        loop = asyncio.get_running_loop()

        async def simulated_wait(state, now):
            pending.set()
            await asyncio.Event().wait()

        def advance(store, settings):
            loop.call_soon_threadsafe(progressed.set)

        monkeypatch.setattr(jobs, "dispatch", simulated_wait)
        monkeypatch.setattr(jobs, "advance", advance)
        store = SimpleNamespace(read=lambda: SimpleNamespace(body={"playing": False}))
        state = SimpleNamespace(settings=settings, playing=True, store=store)
        task = asyncio.create_task(jobs.loop(state))
        try:
            await asyncio.wait_for(pending.wait(), 2)
            await asyncio.wait_for(progressed.wait(), 2)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(run())
