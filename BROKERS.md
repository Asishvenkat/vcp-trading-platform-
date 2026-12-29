# Market data and paper execution

The desk always executes against the synthetic paper ledger. Connecting FYERS
only provides a separate, authenticated market data feed. Account balances,
signals, order history and the replay clock continue to belong to the simulator.

| Adapter | Data source | Orders |
| --- | --- | --- |
| `MockBroker` | Completed synthetic sessions | Rejected |
| `PaperTradingBroker` | Same synthetic sessions | In-memory risk checks and simulated fills, persisted by the desk |
| `FyersBroker` | FYERS profile check, history and optional data socket | Rejected |

These adapters expose `health()`, `history(symbol, start, end, resolution)`,
`stream(symbols, on_tick, stop_event)` and `place_order(...)`. The FYERS
REST client permits only three hard-coded paths. The SDK dependency is
optional and supplies only the data socket. No FYERS order adapter or real
trading configuration exists. A future live implementation would require
separate manual activation, authorized sessions, registered static IP and
regulatory checks, verified protective orders and independent risk validation.

## Run without credentials

Use the normal demo startup. Open Broker settings to check the paper service.
To inspect completed demo history while signed in, open
`/api/broker/history?provider=mock&symbol=SBIN&start=2026-06-11&end=2026-06-11&resolution=5`
on the same host. The quote stream replays the last *completed* historical
session, keeping unseen bars from the current replay private.

## Optional FYERS setup

1. Use a private, password-protected instance with a single API process. Set
   `OPERATOR_NAME` and `PASSWORD_HASH` in the local environment. With the
   backend virtual environment active, generate an Argon2id hash interactively
   using `python -c 'from argon2 import PasswordHasher; from getpass import getpass; print(PasswordHasher().hash(getpass()))'`.
   Keep the hash in single quotes in a dotenv file and use `SECURE_COOKIE=true`
   on HTTPS. Keep the environment file private and outside version control.
2. Register an application with [FYERS](https://myapi.fyers.in/) and review
   its [API v3 documentation](https://myapi.fyers.in/docsv3). Configure
   `FYERS_CLIENT_ID`, `FYERS_SECRET` and the exact registered
   `FYERS_REDIRECT_URI` on the server. Use an HTTPS callback you control or a
   localhost callback for local development. Suppress callback query logging
   because the provider redirects with a short-lived authorization code.
3. Restart the server, sign in and start authorization from Broker settings.
   Complete login with FYERS. Copy the returned `auth_code` and `state`
   from the registered redirect into the corresponding fields. The server
   verifies a single-use, session-bound state with a ten-minute lifetime.
   A failed exchange requires a new authorization flow.
4. The exchanged access token stays in server memory and is never returned to
   the browser. Restarting the process clears it. Alternatively, inject
   `FYERS_ACCESS_TOKEN` from a private environment together with the client
   ID before startup. A separate ARQ worker can only see credentials supplied
   to that worker's environment. Reauthorize expired sessions via FYERS.
   Revoke broker access at FYERS when finished and remove configured tokens.

REST history and profile checks use the base installation. For the optional
binary quote feed, install the official SDK in a dedicated Python 3.12
environment and run the backend from that environment.

```sh
cd backend
python3 -m venv .local/fyers
.local/fyers/bin/python -m pip install -r requirements-fyers.txt
.local/fyers/bin/python -m pip check
.local/fyers/bin/python -m alembic upgrade head
.local/fyers/bin/python -m uvicorn app.main:app --port 9000 --no-access-log
```

The official SDK pins several older libraries. Review them before connecting
to an external feed. Keep this optional environment separate from the demo.
Runtime access to `api-t1.fyers.in` and `socket.fyers.in` must be permitted.
No live FYERS credentials or market connection were used in automated tests.

## Authenticated endpoints

All operations require the desk session cookie. Send POSTs from the same
origin with header `X-Pivot: app` and JSON bodies. Never put broker credentials
in URLs to the desk. Provider names are `mock`, `paper` and `fyers`.

| Method and path | Purpose |
| --- | --- |
| `GET /api/broker/health?provider=paper` | Provider status and a permanently false `live_orders` flag |
| `POST /api/broker/auth` | Start a new authorization challenge and return a login URL |
| `POST /api/broker/exchange` | Exchange JSON `{"code":"…","state":"…"}` once and return status |
| `GET /api/broker/history` | Supply `provider`, `symbol`, ISO `start` and `end` dates, and `resolution=D` or `5` |
| `WS /api/broker/stream?provider=mock&symbols=SBIN,INFY` | Receive quote messages containing symbol, time, price, cumulative volume and simulation flag |

History takes inclusive dates in Asia/Kolkata. Five-minute times represent
candle closes. Duplicate times are consolidated and incomplete FYERS candles
are excluded. FYERS OHLCV does not supply historical spreads. The data
endpoint does not substitute demo quotes on provider failures.

This implementation limits one REST process to one request per 750 ms and
5,000 per rolling 24 hours. It pages 365 calendar days per daily request and
30 days per intraday request. Each UI request covers at most 1,095 daily or
60 intraday calendar days. Transient GET failures receive up to two retries,
with backoff and provider pauses. The access-code exchange is single attempt.
The quote socket allows one FYERS subscription per process and up to 200 NSE
equities per connection. It delegates transport reconnection to the SDK,
resubscribes after connection and closes slow subscribers. A disconnected
consumer must establish a new WebSocket. Respect any stricter limits on the
registered account and reserve budget for other clients or workers.
