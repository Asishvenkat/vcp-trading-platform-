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

## Signal intelligence and paper execution

Run the normal demo or follow [deployment](DEPLOYMENT.md). On an existing installation back up the database and run `cd backend && .venv/bin/python -m alembic upgrade head` with the installation's database settings. Restart the single web worker. Keep `ENABLE_SCHEDULER=true` for continuous ingestion, outgoing alerts and simulated exits.

1. Start with **Live Signals**. Submit `BUY INFY @ 1500-1510 SL 1470 TGT 1560/1600 SWING` as a format example. Without fresh FYERS data it will fail validation. Missing levels require review. Select the symbol to inspect checks and add a Trading Journal note. Reset the synthetic replay and step through a breakout to try the VCP route offline.
2. Review **Signal Rules**. Demonstration defaults include a 15-minute age limit, 80% confidence, 2% entry distance, 1× reward/risk and duplicate filtering per source, stock, direction, range and IST day. Use uppercase NSE symbols, comma-separated categories and 24-hour IST times. Capital, exposure and loss limits are percentages. Unavailable fundamentals fail enabled cap checks. The legacy VCP route starts with its existing paper automation and strategy levels. Manual research inherits global Alert only. Every newly selected Telegram source starts in Alert only.
3. Use **Execution Settings** to choose Alert only, automatic paper trading, disabled, or a manual approval preview. The preview cannot place orders. Live automatic execution is unavailable. **Risk management → Halt entries** stops new simulated buys. See FYERS paper positions under Live Signals and Trading Journal and synthetic positions under Paper trading.
4. Compare sources under **Source Analytics**. Compare closed simulations separately from sampled market crossings. No performance estimate guarantees future returns.

### Authorized Telegram connection

Use an account with permission to read and process the selected content. Obtain your own Telegram API ID and hash from my.telegram.org. In a trusted local terminal with backend requirements installed, run `cd backend && .venv/bin/python -m app.authorize_telegram`. Complete the Telegram login and any two-step verification locally. This creates new mode-0600 files under `~/.config/pivotflow` and refuses to overwrite existing files. Supply the contents of `session.enc` as TELEGRAM_SESSION and `session.key` separately as SESSION_KEY through a secret manager. Move the key out of the provisioning directory after secure import. Never paste login codes, credentials or sessions into the dashboard, logs or Git.

Set PASSWORD_HASH as described in DEPLOYMENT.md and enable secure cookies behind HTTPS. Restart the service. Under **Telegram Sources**, check Connected, choose Monitor on an accessible group or channel, then test a message, an edit and a deletion in a private authorized test group. Verify one original, a review-only edit, and deletion markers. Pause and resume, restart, and check that replayed messages do not generate additional orders. Reconnect refreshes the account client. For a revoked session, revoke the old device in Telegram, securely retire the local files and provision again. The reader requires Telegram MTProto network access.

Outgoing alerts use a separate bot via TELEGRAM_TOKEN and TELEGRAM_CHAT_ID. Inject these through encrypted secret storage. Start the bot or grant it posting rights to the destination, preferably separate from monitored groups. Configure **Alerts**, trigger a review and verify both the actual message and Delivered status. Pending alerts can be delivered when a bot is configured later. Existing desk notifications retain their original delivery behavior.

### Market data and optional AI

Follow [FYERS authorization](BROKERS.md) and set FYERS_CLIENT_ID and FYERS_ACCESS_TOKEN on the server. During an NSE session confirm the read-only /data/quotes response has a matching NSE equity, last price, volume and epoch trade timestamp. Compare the dashboard snapshot with FYERS and verify history through the prior session. Try a current recommendation in Alert only, then test Paper with a small allocation. Verify a stale or revoked token produces rejection. No synthetic fallback exists.

AI is off by default. Only if authorized to send message contents to OpenAI, set AI_KEY and AI_MODEL to an account key and chat-completions model. Restart and try a complex recommendation. The parser checks generated symbols and numeric tokens against the message and forces assisted results to Review. Test missing data and invented values before use. No model tools or order permissions are provided.

See [implementation report](SIGNAL_REPORT.md) for verification, scope limits and deployment prerequisites.
