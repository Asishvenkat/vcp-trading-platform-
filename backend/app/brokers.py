"""Read-only FYERS v3 and offline adapters. No live execution client exists.

The REST paths mirror FYERS API v3. Use the optional official data socket for
the binary quote feed. The default app imports and runs without that SDK.
"""

import asyncio
import hashlib
import os
import secrets
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from queue import Empty, Full, Queue
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import auth, engine
from .calendar_nse import IST, is_open, sessions
from .config import Settings
from .ingest import ticker
from .market import demo, intraday

API = "https://api-t1.fyers.in/api/v3"
HISTORY = "https://api-t1.fyers.in/data/history"
QUOTES = "https://api-t1.fyers.in/data/quotes"
Provider = Literal["mock", "paper", "fyers"]
Resolution = Literal["D", "5"]
TickHandler = Callable[[dict], None]


class BrokerError(ValueError):
    """A message safe to surface without upstream payloads, tokens or URLs."""


def _range(start: str, end: str, resolution: str) -> tuple[date, date]:
    if resolution not in ("5", "D"):
        raise BrokerError("Choose D or 5 for daily or five-minute candles")
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if last < first or (last - first).days >= (60 if resolution == "5" else 1095):
        raise BrokerError("Choose up to 60 days intraday or 1,095 days daily")
    return first, last


def _symbols(values: list[str]) -> list[str]:
    if not 1 <= len(values) <= 200:
        raise BrokerError("Subscribe to 1–200 equities at a time")
    return list(dict.fromkeys(ticker(s) for s in values))


class ReadOnlyBroker:
    def place_order(self, *args, **kwargs):
        raise BrokerError("Orders are available only through the paper simulator")


class MockBroker(ReadOnlyBroker):
    provider = "mock"

    def health(self) -> dict:
        return {
            "provider": self.provider,
            "configured": True,
            "connected": True,
            "message": "Synthetic NSE feed available",
            "live_orders": False,
        }

    def history(
        self, symbol: str, start: str, end: str, resolution: Resolution = "D"
    ) -> list[dict]:
        _range(start, end, resolution)
        name = ticker(symbol)
        candles = demo()[0].get(name)
        if not candles:
            raise BrokerError("Symbol unavailable in demo history")
        result = []
        for i, candle in enumerate(candles):
            if start <= candle["time"] <= end:
                if resolution == "D":
                    result.append(candle.copy())
                else:
                    result.extend(intraday(candles, i, name))
        return result

    def stream(
        self, symbols: list[str], on_tick: TickHandler, stop: threading.Event
    ) -> None:
        # A separate completed session avoids revealing future replay observations.
        history = demo()[0]
        tapes = {}
        for symbol in _symbols(symbols):
            if symbol not in history:
                raise BrokerError("Symbol unavailable in demo history")
            day = history[symbol][-1]["time"]
            tapes[symbol] = self.history(symbol, day, day, "5")
        volumes = dict.fromkeys(tapes, 0)
        for batch in zip(*tapes.values(), strict=True):
            for symbol, bar in zip(tapes, batch, strict=True):
                if stop.is_set():
                    return
                volumes[symbol] += bar["volume"]
                on_tick(
                    {
                        "symbol": symbol,
                        "time": bar["time"],
                        "price": bar["close"],
                        "volume": volumes[symbol],
                        "simulated": True,
                    }
                )
            if stop.wait(0.1):
                return


class PaperTradingBroker(MockBroker):
    provider = "paper"

    def place_order(self, *args, **kwargs):
        return engine.order(*args, **kwargs)


class _Budget:
    """One conservative, process-wide budget across retries and HTTP callers."""

    def __init__(self):
        self.calls = deque()
        self.lock = threading.Lock()
        self.resume = 0.0

    def defer(self, seconds: float):
        with self.lock:
            self.resume = max(self.resume, time.monotonic() + seconds)

    def acquire(self):
        while True:
            with self.lock:
                now = time.monotonic()
                while self.calls and now - self.calls[0] >= 86400:
                    self.calls.popleft()
                if len(self.calls) >= 5000:
                    raise BrokerError("FYERS daily request budget exhausted")
                delay = max(
                    self.resume - now, self.calls[-1] + 0.75 - now if self.calls else 0
                )
                if delay <= 0:
                    self.calls.append(now)
                    return
                if delay > 10:
                    raise BrokerError("FYERS requested a longer pause. Retry later.")
            time.sleep(delay)


_budget = _Budget()
_socket_lock = threading.Lock()  # The official SDK keeps a singleton quote socket.


def _request(
    url: str,
    *,
    token: str | None = None,
    params: dict | None = None,
    body: dict | None = None,
) -> dict:
    """Use a fixed endpoint allowlist. A single-use authorization code is never retried."""
    if url not in (API + "/profile", API + "/validate-authcode", HISTORY, QUOTES):
        raise BrokerError("Unsupported broker operation")
    headers = {"version": "3"}
    if token:
        headers["Authorization"] = token
    attempts = 1 if body else 3
    for attempt in range(attempts):
        _budget.acquire()
        try:
            response = httpx.request(
                "POST" if body else "GET",
                url,
                params=params,
                json=body,
                headers=headers,
                timeout=8,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            _budget.defer(2**attempt)
            continue
        if response.status_code == 429 or 500 <= response.status_code < 600:
            retry = response.headers.get("retry-after", "")
            _budget.defer(float(retry) if retry.isdecimal() else 2**attempt)
            continue
        if response.status_code in (401, 403):
            raise BrokerError("FYERS authorization failed. Sign in again.")
        if not response.is_success:
            raise BrokerError("FYERS rejected the request")
        try:
            data = response.json()
        except ValueError:
            raise BrokerError("Invalid FYERS response") from None
        if not isinstance(data, dict) or data.get("s") not in ("ok", "no_data"):
            raise BrokerError(
                "FYERS returned an error. Check authorization and request parameters."
            )
        return data
    raise BrokerError("FYERS unavailable or rate limited. Retry later.")


def _decode_candle(record: list, resolution: Resolution, now: datetime) -> dict | None:
    try:
        timestamp, open_, high, low, close, volume = record[:6]
        beginning = datetime.fromtimestamp(timestamp, tz=IST)
        if resolution == "D":
            spans = sessions(beginning.date())
            if not spans:
                return None
            finish = datetime.combine(beginning.date(), spans[-1][1], tzinfo=IST)
            stamp = beginning.date().isoformat()
        else:
            if (
                not is_open(beginning)
                or beginning.minute % 5
                or beginning.second
                or beginning.microsecond
            ):
                return None
            finish = beginning + timedelta(minutes=5)
            stamp = finish.isoformat()[:16]
        if finish > now:
            return None
        if not (
            0 < low <= open_ <= high <= 1e9
            and low <= close <= high
            and 0 <= volume <= 1e15
            and int(volume) == volume
        ):
            raise ValueError
        return {
            "time": stamp,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": int(volume),
        }
    except (ValueError, TypeError, KeyError, OverflowError, OSError):
        raise BrokerError("Invalid candle received from FYERS") from None


class _HistoryCache:
    """Short-lived, process-local page cache scoped to one authorization grant.

    Keep data server-side and copy on read. Prior sessions expire in 30 minutes
    to pick up corrections. The current day rolls over on five-minute boundaries.
    """

    def __init__(self):
        self.pages = OrderedDict()
        self.lock = threading.Lock()
        self.requests = [threading.Lock() for _ in range(16)]

    def get(self, key: tuple, fetch: Callable[[], list[dict]], ttl: int) -> list[dict]:
        # Single-flight even when two comparisons are started simultaneously.
        with self.requests[hash(key) % len(self.requests)]:
            with self.lock:
                cached = self.pages.get(key)
                if cached and cached[0] > time.monotonic():
                    self.pages.move_to_end(key)
                    return [bar.copy() for bar in cached[1]]
            bars = fetch()
            if bars:
                with self.lock:
                    self.pages[key] = (time.monotonic() + ttl, bars)
                    self.pages.move_to_end(key)
                    while len(self.pages) > 128:
                        self.pages.popitem(last=False)
            return [bar.copy() for bar in bars]


_history_cache = _HistoryCache()


def _page(
    token: str,
    symbol: str,
    resolution: Resolution,
    first: date,
    last: date,
    now: datetime,
) -> list[dict]:
    """Fetch completed observations without caching credentials, failures or empty pages."""

    def fetch():
        response = _request(
            HISTORY,
            token=token,
            params={
                "symbol": f"NSE:{symbol}-EQ",
                "resolution": resolution,
                "date_format": "1",
                "range_from": first.isoformat(),
                "range_to": last.isoformat(),
                "cont_flag": "1",
            },
        )
        candles = response.get("candles", [])
        if not isinstance(candles, list):
            raise BrokerError("Invalid FYERS history response")
        result = {}
        for record in candles:
            bar = _decode_candle(record, resolution, now)
            if bar and first.isoformat() <= bar["time"][:10] <= last.isoformat():
                result[bar["time"]] = bar
        return [result[stamp] for stamp in sorted(result)]

    current = last >= now.date()
    key = (
        hashlib.sha256(token.encode()).digest(),
        symbol,
        resolution,
        first,
        last,
        int(now.timestamp()) // 300 if current else None,
    )
    return _history_cache.get(key, fetch, 30 if current else 1800)


def _quote(message: dict) -> dict:
    """Normalize a Standard SymbolUpdate, retaining the exchange's event time.

    The day volume is cumulative. A missing/one-sided or crossed book has no
    actionable spread. Never report a zero-cost market for an unknown quote.
    """
    price = float(message["ltp"])
    volume = float(message["vol_traded_today"])
    when = datetime.fromtimestamp(message["exch_feed_time"], tz=IST)
    if not (0 < price <= 1e9 and 0 <= volume <= 1e15 and volume.is_integer()):
        raise ValueError("Invalid FYERS trade")
    result = {
        "symbol": ticker(message["symbol"]),
        "time": when.isoformat(timespec="seconds"),
        "price": price,
        "volume": int(volume),
        "simulated": False,
    }
    for field, name in (
        ("open_price", "day_open"),
        ("bid_price", "bid"),
        ("ask_price", "ask"),
    ):
        try:
            value = float(message[field])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if 0 < value <= 1e9:
            result[name] = value
    if "bid" in result and "ask" in result and result["bid"] <= result["ask"]:
        bid, ask = result["bid"], result["ask"]
        result["spread"] = round((ask - bid) * 200 / (ask + bid), 8)
    return result


def _data_socket(**kwargs):
    try:
        from fyers_apiv3.FyersWebsocket.data_ws import FyersDataSocket
    except ImportError:
        raise BrokerError(
            "Install the optional FYERS socket dependencies to subscribe"
        ) from None
    return FyersDataSocket(**kwargs)


class FyersBroker(ReadOnlyBroker):
    provider = "fyers"

    def __init__(self, settings: Settings):
        self.settings = settings

    def _token(self) -> str:
        source = self.settings.fyers_access_token
        client = self.settings.fyers_client_id
        if not client or not source or not self.settings.password_hash:
            raise BrokerError(
                "FYERS requires a password-protected operator and an authorized session"
            )
        raw = source.get_secret_value().removeprefix(client + ":")
        if (
            not raw
            or not (client + raw).isascii()
            or any(not s.isprintable() for s in (client, raw))
        ):
            raise BrokerError("Invalid FYERS credentials")
        return f"{client}:{raw}"

    def health(self) -> dict:
        cfg = self.settings
        configured = bool(
            cfg.fyers_client_id
            and (
                cfg.fyers_access_token or (cfg.fyers_secret and cfg.fyers_redirect_uri)
            )
        )
        result = {
            "provider": self.provider,
            "configured": configured,
            "connected": False,
            "live_orders": False,
        }
        try:
            _request(API + "/profile", token=self._token())
        except BrokerError as exc:
            return {**result, "message": str(exc)}
        return {
            **result,
            "connected": True,
            "message": "Authenticated for read-only market data",
        }

    def authorization_url(self, state: str) -> str:
        cfg = self.settings
        uri = urlparse(cfg.fyers_redirect_uri)
        if not (
            cfg.password_hash
            and cfg.fyers_client_id
            and cfg.fyers_secret
            and uri.netloc
            and (
                uri.scheme == "https"
                or (uri.scheme == "http" and uri.hostname in ("localhost", "127.0.0.1"))
            )
        ):
            raise BrokerError(
                "Configure an operator password and FYERS application credentials with a registered redirect"
            )
        return (
            API
            + "/generate-authcode?"
            + urlencode(
                {
                    "client_id": cfg.fyers_client_id,
                    "redirect_uri": cfg.fyers_redirect_uri,
                    "response_type": "code",
                    "state": state,
                }
            )
        )

    def exchange(self, code: str) -> SecretStr:
        cfg = self.settings
        if not (
            cfg.password_hash
            and cfg.fyers_client_id
            and cfg.fyers_secret
            and code.strip()
        ):
            raise BrokerError("FYERS authorization is not configured")
        app_hash = hashlib.sha256(
            f"{cfg.fyers_client_id}:{cfg.fyers_secret.get_secret_value()}".encode()
        ).hexdigest()
        response = _request(
            API + "/validate-authcode",
            body={
                "grant_type": "authorization_code",
                "appIdHash": app_hash,
                "code": code.strip(),
            },
        )
        token = response.get("access_token")
        if not token or not isinstance(token, str):
            raise BrokerError("No FYERS access token returned")
        return SecretStr(token)

    def history(
        self, symbol: str, start: str, end: str, resolution: Resolution = "D"
    ) -> list[dict]:
        first, last = _range(start, end, resolution)
        name = ticker(symbol)
        chunk = 365 if resolution == "D" else 30
        result = []
        now = datetime.now(IST)
        token = self._token()
        while first <= last:
            until = min(first + timedelta(days=chunk - 1), last)
            result.extend(_page(token, name, resolution, first, until, now))
            first = until + timedelta(days=1)
        return result

    def stream(
        self, symbols: list[str], on_tick: TickHandler, stop: threading.Event
    ) -> None:
        token = self._token()
        requests = [f"NSE:{s}-EQ" for s in _symbols(symbols)]
        if not _socket_lock.acquire(blocking=False):
            raise BrokerError("A FYERS quote stream is already active")
        failed = threading.Event()

        def tick(message):
            if (
                stop.is_set()
                or not isinstance(message, dict)
                or message.get("symbol") not in requests
            ):
                return
            try:
                on_tick(_quote(message))
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                failed.set()

        def connected():
            failed.clear()
            socket.subscribe(symbols=requests, data_type="SymbolUpdate")

        try:
            # The SDK configures file logging even when write_to_file is false.
            # Route that file to the null device in a private temporary directory.
            with TemporaryDirectory(prefix="pivot-socket-") as folder:
                Path(folder, "fyersDataSocket.log").symlink_to(os.devnull)
                socket = _data_socket(
                    access_token=token,
                    log_path=folder,
                    litemode=False,
                    write_to_file=False,
                    reconnect=True,
                    reconnect_retry=5,
                    on_connect=connected,
                    on_message=tick,
                    on_error=lambda _: failed.set(),
                    on_close=lambda _: None,
                )
                try:
                    socket.connect()
                    disconnected_since = None
                    while not stop.wait(0.2):
                        if socket.is_connected() and not failed.is_set():
                            disconnected_since = None
                        else:
                            disconnected_since = disconnected_since or time.monotonic()
                            if time.monotonic() - disconnected_since > 30:
                                raise BrokerError("FYERS market data disconnected")
                            # The SDK retries transport failures and resubscribes.
                            if socket.is_connected() and failed.is_set():
                                raise BrokerError("FYERS quote subscription failed")
                finally:
                    socket.close_connection()
        except BrokerError:
            raise
        except Exception:  # noqa: BLE001 - never expose exceptions with SDK credentials
            raise BrokerError("FYERS quote stream unavailable") from None
        finally:
            _socket_lock.release()


router = APIRouter(prefix="/api/broker")
ws_router = APIRouter(prefix="/api/broker")
_challenge_lock = threading.Lock()


def _provider(provider: Provider, settings: Settings):
    if provider == "fyers":
        return FyersBroker(settings)
    if provider == "mock":
        return MockBroker()
    return PaperTradingBroker()


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: SecretStr = Field(min_length=1, max_length=8192)
    state: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


@router.get("/health")
def health(request: Request, provider: Provider = "paper"):
    state = request.app.state
    result = _provider(provider, state.settings).health()
    if provider == "fyers":
        state.fyers_connected = result["connected"]
    return result


@router.post("/auth")
def authorize(request: Request):
    state = request.app.state
    challenge = secrets.token_urlsafe(32)
    url = FyersBroker(state.settings).authorization_url(challenge)
    key = auth.digest(request.cookies[auth.COOKIE])
    with _challenge_lock:
        now = time.monotonic()
        challenges = getattr(state, "fyers_challenges", {})
        state.fyers_challenges = {k: v for k, v in challenges.items() if v[1] > now}
        state.fyers_challenges[key] = (auth.digest(challenge), now + 600)
    return {"url": url}


@router.post("/exchange")
def exchange(request: Request, grant: Grant):
    state = request.app.state
    key = auth.digest(request.cookies[auth.COOKIE])
    with _challenge_lock:
        prior = getattr(state, "fyers_challenges", {}).pop(key, None)
    if (
        not prior
        or prior[1] <= time.monotonic()
        or not secrets.compare_digest(prior[0], auth.digest(grant.state))
    ):
        raise HTTPException(400, "Missing or expired authorization state. Start again.")
    broker = FyersBroker(state.settings)
    state.settings.fyers_access_token = broker.exchange(grant.code.get_secret_value())
    return health(request, "fyers")


@router.get("/history")
def history(
    request: Request,
    symbol: str,
    start: date,
    end: date,
    resolution: Resolution = "D",
    provider: Provider = "mock",
):
    broker = _provider(provider, request.app.state.settings)
    bars = broker.history(symbol, start.isoformat(), end.isoformat(), resolution)
    return {
        "provider": provider,
        "simulated": provider != "fyers",
        "symbol": ticker(symbol),
        "resolution": resolution,
        "bars": bars,
    }


@ws_router.websocket("/stream")
async def stream(ws: WebSocket, symbols: str, provider: Provider = "mock"):
    """A quote-only pipe, isolated from replay and execution. Recheck revocation."""
    state = ws.app.state
    token = ws.cookies.get(auth.COOKIE)
    origin = urlparse(ws.headers.get("origin", ""))
    if (
        origin.geturl()
        and (
            origin.scheme not in ("http", "https")
            or origin.netloc != ws.headers.get("host")
        )
    ) or not await asyncio.to_thread(auth.signed_in, state, token):
        await ws.close(code=1008)
        return
    await ws.accept()
    stop = threading.Event()
    updates = Queue(maxsize=1000)
    broker = _provider(provider, state.settings)

    def enqueue(item):
        try:
            updates.put_nowait(item)
        except Full:
            # Back pressure: a slow subscriber must reconnect for a fresh stream.
            stop.set()

    def forward():
        try:
            broker.stream(symbols.split(","), enqueue, stop)
        except (BrokerError, ValueError) as exc:
            enqueue({"type": "error", "message": str(exc)})
        except Exception:  # noqa: BLE001 - send only generic errors across the socket
            enqueue({"type": "error", "message": "Quote stream interrupted"})
        finally:
            enqueue(None)

    threading.Thread(target=forward, daemon=True).start()
    receive = asyncio.create_task(ws.receive())
    deadline = time.monotonic() + 5
    try:
        while not stop.is_set():
            if receive.done():
                if receive.result()["type"] == "websocket.receive":
                    await ws.close(code=1008)
                return
            if time.monotonic() >= deadline:
                if not await asyncio.to_thread(auth.signed_in, state, token):
                    await ws.close(code=1008)
                    return
                deadline = time.monotonic() + 5
            try:
                tick = await asyncio.to_thread(updates.get, True, 0.5)
            except Empty:
                continue
            if tick is None:
                await ws.close()
                return
            await ws.send_json({"type": "tick", "provider": provider, **tick})
        await ws.close(code=1013)
    except WebSocketDisconnect:
        pass
    finally:
        stop.set()
        receive.cancel()
