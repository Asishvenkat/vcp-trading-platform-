# Service contracts

Use `/docs` on the local FastAPI server for request schemas. The React types in `frontend/src/types.ts` and `ledger.ts` describe the main responses. All non-public requests require the session cookie. All writes require `X-Pivot: app` and an allowed same origin.

## API

| Operation | Purpose |
| --- | --- |
| GET /api/health | Verify database connectivity and confirm paper mode |
| GET /api/auth | Inspect demo and session status |
| POST /api/auth/login | Authenticate with demo flag or operator credentials |
| POST /api/auth/logout | Revoke the current session |
| GET /api/state | Fetch the current desk revision, stocks, ledger, metrics, controls and logs |
| WS /api/stream | Receive quotes and revision notices for the simulated session |
| GET /api/stocks/{symbol} | Read prior daily history and observed intraday candles |
| POST /api/scan | Recompute setups from the prior completed sessions |
| POST /api/watch/{symbol} | Toggle watchlist membership |
| POST /api/replay | Play, pause, step, change speed, start empty or restore sample |
| POST /api/controls | Set automatic entries or emergency halt |
| POST /api/orders/preview | Estimate execution against a detached account |
| POST /api/orders | Place a paper order with an idempotency key |
| POST /api/reconcile | Reconstruct inventory and balances from recorded fills |
| POST /api/trades/{trade_id} | Save a trade note |
| POST /api/read | Mark in-app notifications as read |
| GET /api/schema | Get field descriptions, default values, bounds and choices |
| POST /api/config | Validate and save scanner, entry and risk settings |
| POST /api/schedule | Set maintenance times in IST |
| POST /api/backtest | Run a date and symbol subset with optional holdout |

See [catalog](../CATALOG.md) and [broker](../BROKERS.md) for the remaining data APIs.

## Internal contracts

- `market.demo()` returns two read-only symbol maps containing daily rows and five-minute rows in ascending order. Time is an ISO date or a local IST interval close. A cursor of zero is 09:15 and exposes no intraday liquidity. The first completed bar is at 09:20.
- A bar contains time, open, high, low, close, volume, rvol and spread. Synthetic path metadata is consumed only by the fill simulator. Relative volume is a multiple. Spreads and percentage settings use percentage points. Costs use basis points. Money uses Indian rupees.
- `scanner.scan` returns one explanation per symbol. A setup can be rejected, developing, valid, near a breakout, broken out or invalidated. `signals.evaluate` consumes one observed quote, the known session open and the prior setup. It has no side effects.
- `engine.process` advances a single account with a time-aligned set of bars. The engine manages exits, cooldowns, deduplication and order outcomes. Every position is long and holds whole shares. Orders, trades and events are newest first. Equity marks are chronological.
- `backtest.run` creates fresh accounts, reconstructs historical intraday paths, runs the shared engine and returns metrics, orders, signals, a journal, open positions and disclosures. Multiple runs compare strategies without sharing money.
