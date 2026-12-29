# PivotFlow

A local paper trading desk for exploring volatility contraction patterns in Indian equities. It includes a synthetic NSE session, a configurable scanner, automatic or manual paper orders and a historical strategy lab. **All execution is simulated.** The optional FYERS connection is read-only. No order route connects to a broker.

![PivotFlow dashboard](docs/dashboard.png)

## Start the demo

In the repository root with Bash, Python 3.12, Node 22.12+ and npm, run

```sh
./demo
```

Open [127.0.0.1:3000](http://127.0.0.1:3000) on the machine running the command. The first run installs dependencies, applies migrations to SQLite and builds the React client. It needs package registry access. No Docker, keys, broker account or environment file is required. For a different port run `PORT=3001 ./demo`.

**Login** opens automatically in local demo mode. After signing out, select **Open demo**. Everyone with access to this instance shares one paper ledger. Keep it private. [Setup and recovery](DEPLOYMENT.md) covers optional password login, PostgreSQL, Redis, ARQ and backups.

## Try a session

1. The sample begins at **10:15 IST on 12 June 2026**, with two overnight holdings and breakout entries. Inspect **VCP scanner → RELIANCE → View chart**. Switch between daily and five-minute candles, toggle levels and read the reasons for each classification.
2. Select **New order** to preview a paper buy or sell. Leave quantity blank to size a buy from account limits or to sell all held shares. A limit is immediate-or-cancel. Review accepted and rejected orders under **Orders**. Annotate exits in **Trade history**.
3. Use **Replay** or **Step five minutes** to advance. The speed selects candles per second. **Reset session → Empty account** starts at 09:15 with the configured capital. Reset replaces orders, notes, positions and notifications. The watchlist, automation choice and emergency halt survive reset.
4. With default settings and automatic entries enabled, RELIANCE breaks out around 09:33 and HDFCBANK around 09:53. Watch the failed HDFCBANK breakout and RELIANCE partial and target exits. Changes to settings or manual trades can change the outcome. **Paper trading → Reconcile account** compares the fill journal with cash, positions, fees and P&L.
5. Change **Strategy** or **Risk management**, save, and replay again. Capital changes apply to the next empty account. **Halt entries** blocks buys and keeps protective and manual sales available. Stops can slip or remain unfilled.
6. **Backtesting** supports all demo stocks, the watchlist or custom symbols. Choose a date range, optional holdout start, entry, stop and costs. **Compare strategies** runs the three entry rules independently. The fixed synthetic universe and modelled price paths cannot establish real-world profitability.

The opening portfolio includes illustrative historical rotation trades, not a backtest of the configured VCP strategy. The example histories, prices and outcomes are fictional. No financial advice is intended.

## Data and operations

- [Market data catalog](CATALOG.md) describes importing an NSE universe, incremental OHLCV, as-of adjustments, diagnostics and independent scans. Open **Market overview → Data catalog**.
- [Broker adapters](BROKERS.md) covers optional FYERS authorization, history and quote streaming. Broker and imported data stay separate from the synthetic trading account.
- [Architecture](ARCHITECTURE.md) explains timing, persistence and execution. [Deployment](DEPLOYMENT.md) covers local operation and restore.
- [Test report](TEST_REPORT.md), [remaining work](REMAINING_WORK.md), [milestones](TASKS.md) and [progress](PROGRESS.md) record verification and scope.
- [Scanner](docs/scanner.png) · [Stock analysis](docs/analysis.png) · [Mobile dashboard](docs/mobile.png)

## Development

Run `./demo` once, then stop it. For live editing use two shells.

```sh
cd backend
.venv/bin/uvicorn app.main:app --port 8100 --reload --no-access-log
```

```sh
cd frontend
npm run dev
```

The Vite server proxies HTTP and WebSocket API traffic. Browse `/docs` on the FastAPI server for the endpoint schema. State-changing requests require an authenticated session and the `X-Pivot: app` header. Use the same header for the initial `POST /api/auth/login` with `{"demo": true}` in demo mode.

```sh
(cd backend && .venv/bin/python -m pytest -q && .venv/bin/ruff check . && .venv/bin/ruff format --check .)
(cd frontend && npm run lint && npm test && npm run build && npm run e2e)
```

Playwright uses installed Chromium or its own browser. If required, run `npx playwright install chromium` from frontend. The browser suite launches an isolated database and service on port 3184. Use an environment without external credentials for tests.
