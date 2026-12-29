"""No external calls. REST, socket contract and failure paths use test doubles."""

import secrets
import threading
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from app import auth, brokers
from app.brokers import BrokerError, FyersBroker, MockBroker, PaperTradingBroker
from app.calendar_nse import IST
from app.config import Settings
from app.engine import RiskConfig, new_account
from app.main import create_app
from app.market import DEMO_DATE


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected_call(*args, **kwargs):
        pytest.fail("Unexpected external request")

    monkeypatch.setattr(httpx, "request", unexpected_call)
    monkeypatch.setattr(brokers, "_budget", brokers._Budget())


@pytest.fixture
def provider():
    return FyersBroker(
        Settings(
            _env_file=None,
            fyers_client_id="FAKE-100",
            password_hash=SecretStr(auth.hasher.hash(secrets.token_urlsafe())),
            fyers_secret=SecretStr(secrets.token_urlsafe()),
            fyers_access_token=SecretStr(secrets.token_urlsafe()),
            fyers_redirect_uri="https://example.invalid/redirect",
        )
    )


def instant(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=IST).timestamp())


def test_real_broker_cannot_submit_even_with_credentials(provider):
    for broker in (provider, MockBroker()):
        with pytest.raises(BrokerError, match="only through the paper"):
            broker.place_order()
    with pytest.raises(BrokerError, match="Unsupported"):
        brokers._request(brokers.API + "/orders", body={"type": "buy"})


def test_paper_broker_cannot_bypass_controls():
    paper = PaperTradingBroker()
    account = new_account(RiskConfig())
    account.halted = True
    bar = paper.history("SBIN", "2026-06-11", "2026-06-11")[0]
    assert (
        paper.place_order(account, "SBIN", "BUY", 1, bar, {}, RiskConfig())["status"]
        == "Rejected"
    )
    assert not account.positions and not paper.health()["live_orders"]


def test_mock_history_exposes_only_closed_past_sessions():
    broker = MockBroker()
    assert broker.history("SBIN", DEMO_DATE, DEMO_DATE, "5") == []
    bars = broker.history("SBIN", "2026-06-11", "2026-06-11", "5")
    daily = broker.history("SBIN", "2026-06-11", "2026-06-11")[0]
    assert len(bars) == 75 and sum(b["volume"] for b in bars) == daily["volume"]
    assert bars[0]["open"] == daily["open"] and bars[-1]["close"] == daily["close"]


def test_missing_credentials_fail_locally(settings):
    broker = FyersBroker(settings)
    assert not broker.health()["connected"]
    with pytest.raises(BrokerError):
        broker.authorization_url("state")
    with pytest.raises(BrokerError):
        broker.history("SBIN", "2026-05-01", "2026-06-11")
    with pytest.raises(BrokerError):
        broker.stream(["SBIN"], print, threading.Event())


def test_read_only_history_chunks_rate_limits_and_deduplicates(monkeypatch, provider):
    requests = []
    candles = [
        [instant("2025-01-02"), 100, 111, 99, 105, 50000],
        [instant("2025-01-01"), 101, 107, 98, 101, 25000],
        [instant("2025-01-01"), 101, 107, 98, 101, 25000],
    ]

    def request(method, url, **kwargs):
        requests.append(kwargs)
        assert (
            method == "GET"
            and url == brokers.HISTORY
            and not kwargs["follow_redirects"]
        )
        assert kwargs["headers"]["Authorization"].startswith("FAKE-100:")
        assert kwargs["params"]["symbol"] == "NSE:M&M-EQ"
        if len(requests) == 1:
            return httpx.Response(429, headers={"retry-after": "1"})
        return httpx.Response(200, json={"s": "ok", "candles": candles})

    monkeypatch.setattr(httpx, "request", request)
    clock = [0.0]
    monkeypatch.setattr(brokers.time, "monotonic", lambda: clock[0])

    def sleep(value):
        clock[0] += value

    monkeypatch.setattr(brokers.time, "sleep", sleep)
    data = provider.history("M&M", "2025-01-01", "2026-01-15")
    assert [d["time"] for d in data] == ["2025-01-01", "2025-01-02"]
    assert len(requests) == 3 and requests[-1]["params"]["range_from"] == "2026-01-01"
    assert clock[0] >= 1.75


def test_intraday_timestamp_is_end_of_interval_in_exchange_time(monkeypatch, provider):
    def response(*args, **kwargs):
        return httpx.Response(
            200,
            json={
                "s": "ok",
                "candles": [[instant("2025-01-02T09:15"), 100, 111, 99, 105, 1234]],
            },
        )

    monkeypatch.setattr(httpx, "request", response)
    data = provider.history("SBIN", "2025-01-02", "2025-01-02", "5")
    assert data[0]["time"] == "2025-01-02T09:20"


def test_negative_or_malformed_prices_are_rejected(monkeypatch, provider):
    def response(*args, **kwargs):
        return httpx.Response(
            200,
            json={
                "s": "ok",
                "candles": [[instant("2025-01-02"), -1, 111, 99, 105, 1234]],
            },
        )

    monkeypatch.setattr(httpx, "request", response)
    with pytest.raises(BrokerError, match="Invalid candle"):
        provider.history("SBIN", "2025-01-01", "2025-01-03")


@pytest.mark.parametrize("status", [401, 403, 302, 500])
def test_failures_never_surface_provider_response_or_token(
    status, monkeypatch, provider, caplog
):
    secret = provider.settings.fyers_access_token.get_secret_value()
    calls = []

    def bad(*args, **kwargs):
        calls.append(kwargs)
        return httpx.Response(status, json={"s": "error", "message": secret})

    monkeypatch.setattr(httpx, "request", bad)
    monkeypatch.setattr(brokers._budget, "acquire", lambda: None)
    result = provider.health()
    assert not result["connected"] and secret not in str(result) + caplog.text
    assert len(calls) == (3 if status == 500 else 1)


def test_sdk_adapter_subscribes_on_reconnect_and_normalizes_ticks(
    provider, monkeypatch
):
    stop = threading.Event()
    events = []

    class FakeSocket:
        def __init__(self, **kwargs):
            assert kwargs["reconnect"] and not kwargs["write_to_file"]
            self.handlers = kwargs

        def connect(self):
            for _ in range(2):
                self.handlers["on_connect"]()
            self.handlers["on_message"](
                {
                    "symbol": "NSE:SBIN-EQ",
                    "ltp": 701.25,
                    "vol_traded_today": 560,
                    "exch_feed_time": instant("2025-01-02T09:15"),
                }
            )
            stop.set()

        def subscribe(self, symbols, data_type):
            assert symbols == ["NSE:SBIN-EQ"] and data_type == "SymbolUpdate"
            events.append("subscribed")

        def close_connection(self):
            events.append("closed")

    monkeypatch.setattr(brokers, "_data_socket", FakeSocket)
    provider.stream(["SBIN"], events.append, stop)
    assert events[:2] == ["subscribed", "subscribed"]
    assert events[2] == {
        "symbol": "SBIN",
        "time": "2025-01-02T09:15:00+05:30",
        "price": 701.25,
        "volume": 560,
        "simulated": False,
    }
    assert events[-1] == "closed"


def test_sdk_failure_releases_lock_and_masks_sensitive_context(provider, monkeypatch):
    def fail(**kwargs):
        raise RuntimeError(kwargs["access_token"])

    monkeypatch.setattr(brokers, "_data_socket", fail)
    with pytest.raises(BrokerError, match="stream unavailable") as error:
        provider.stream(["SBIN"], print, threading.Event())
    assert provider.settings.fyers_access_token.get_secret_value() not in str(error)
    assert not brokers._socket_lock.locked()


def test_http_and_socket_require_an_authenticated_operator(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/broker/health").status_code == 401
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect("/api/broker/stream?symbols=SBIN"),
        ):
            pass


def test_mock_health_history_and_quote_stream(client):
    assert client.get("/api/broker/health?provider=paper").json()["connected"]
    assert not client.get("/api/broker/health?provider=fyers").json()["connected"]
    assert client.post("/api/broker/auth").status_code == 422
    response = client.get(
        "/api/broker/history?symbol=SBIN&start=2026-06-11&end=2026-06-11"
    )
    assert response.json()["simulated"] and len(response.json()["bars"]) == 1
    with client.websocket_connect("/api/broker/stream?symbols=SBIN") as socket:
        tick = socket.receive_json()
        assert (
            tick["simulated"]
            and tick["symbol"] == "SBIN"
            and tick["time"][:10] < DEMO_DATE
        )
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "/api/broker/stream?symbols=SBIN",
            headers={"origin": "https://external.invalid"},
        ),
    ):
        pass


def test_grant_is_session_bound_single_use_and_keeps_token_server_side(
    settings, monkeypatch
):
    password = secrets.token_urlsafe()
    settings.password_hash = SecretStr(auth.hasher.hash(password))
    settings.fyers_client_id = "FAKE-100"
    settings.fyers_secret = SecretStr(secrets.token_urlsafe())
    settings.fyers_redirect_uri = "https://example.invalid/redirect"
    token = secrets.token_urlsafe()
    code = secrets.token_urlsafe()

    def fake_request(method, url, **kwargs):
        if method == "GET":
            assert (
                url == brokers.API + "/profile"
                and kwargs["headers"]["Authorization"] == "FAKE-100:" + token
            )
            return httpx.Response(200, json={"s": "ok"})
        assert url == brokers.API + "/validate-authcode"
        assert (
            kwargs["json"]["code"] == code
            and kwargs["json"]["grant_type"] == "authorization_code"
        )
        return httpx.Response(200, json={"s": "ok", "access_token": token})

    monkeypatch.setattr(httpx, "request", fake_request)
    monkeypatch.setattr(brokers._budget, "acquire", lambda: None)
    with TestClient(create_app(settings)) as client:
        client.headers.update({"X-Pivot": "app"})
        assert (
            client.post(
                "/api/auth/login",
                json={"username": settings.operator_name, "password": password},
            ).status_code
            == 200
        )
        client.post("/api/broker/auth")
        assert (
            client.post(
                "/api/broker/exchange", json={"code": code, "state": "wrong"}
            ).status_code
            == 400
        )
        auth_url = client.post("/api/broker/auth").json()["url"]
        assert settings.fyers_secret.get_secret_value() not in auth_url
        state = parse_qs(urlparse(auth_url).query)["state"][0]
        result = client.post(
            "/api/broker/exchange", json={"code": code, "state": state}
        )
        assert result.json()["connected"] and not result.json()["live_orders"]
        assert token not in result.text and token not in client.get("/api/state").text
        assert (
            client.post(
                "/api/broker/exchange", json={"code": code, "state": state}
            ).status_code
            == 400
        )
