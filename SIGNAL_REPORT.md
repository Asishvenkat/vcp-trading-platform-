# PivotFlow signal implementation report

## Baseline and integration

The remote main branch contained a single README at 36c3321. The full application was on feature/vcp-paper-trading at 456429d. This change extends that branch. It retains FastAPI, SQLAlchemy, Alembic, the React client, Redis/ARQ maintenance, account authentication and the existing read-only FYERS adapter. It does not deploy or enable broker submission.

| Area | Implemented behavior |
|---|---|
| Telegram | Encrypted Telethon session provisioning, discovery, opt-in sources, monitoring state, status, reconnect, cursors, message versions and deletion flags |
| Extraction | Deterministic multi-call parser, NSE ticker normalization, explicit prices, range, targets, direction and category, optional OpenAI review suggestions |
| Market | FYERS quotes and daily candles, price freshness, IST calendar, scanner, trend, moving averages, relative volume and RSI. Synthetic replay stays isolated |
| Routing | Global and source rules, per-check evidence, alerts, virtual entries and protective exits, preview-only proposals, no live order mode |
| Research | Live Signals, Trading Journal with notes, filters, source comparison, qualification bars, tagged observed outcomes and realized paper metrics |
| Operations | Database-backed audit and outbox, subscription preferences, throttling, owner checks, emergency halt, migrations and Compose settings |

## Operational limits

- This remains a private single-operator lab. The signal tables are operator-scoped. The original desk and market catalog remain shared within one installation. Use separate installations for unrelated users. A public multi-tenant service would require a separate identity and tenancy project.
- The worker checks selected Telegram dialogs about every ten seconds plus processing time, up to 100 new messages per source per pass. It checks the latest 50 retained message IDs for edits and deletions. It cannot reconstruct transient messages, earlier revisions or changes outside that window. Monitoring starts when enabled. Removed sources retain audit and journal history. Messages are restricted to 4,096 characters and 12 candidates. Media recognition is absent.
- The deterministic parser targets explicit English ticker calls. It does not resolve arbitrary company aliases. Confidence is a heuristic. Missing categories remain Unknown. Application settings never come from message text. AI output may misassign values that are present in text and always requires human review. Resubmit verified research manually. No promotion of a review record to an order is provided.
- The FYERS adapter expects a matching equity and a trade timestamp no more than 60 seconds old. Calendar coverage is documented in calendar_nse.py through 2026. Missing technical inputs fail enabled checks. No market cap provider is connected. Single-symbol history screening cannot provide meaningful cross-sectional relative strength. Relative volume compares cumulative session volume with the prior 20 full sessions. RSI uses a simple 14-change window.
- Quotes are sampled, not a tick archive. Same-day observations begin only after qualification. Gaps, outages, schedule pauses and process downtime can miss crossings. The wall-clock account simulates long entries and the first target or protective stop, with fees and slippage. It has separate capital and risk counters from replay. Categories filter signals but do not force end-of-day liquidation. Existing paper trade history and the new signal journal remain separate views. The existing sample portfolio is excluded from source analytics. Results depend on simulated assumptions.
- Desk and signal alerts use the same outbound bot. New alert subscriptions and retry tracking apply to signal events only. If delivery is unconfigured the queue remains pending. Keep the destination private. Attempts are retried up to five times. Network ambiguity can duplicate a remote notification. Audit and message text are database content. Restrict database access, encrypt volumes and backups, and establish retention before sustained use. Journal reads aggregate all rows and hub writes serialize JSON. High-volume operation needs retention, pagination and load testing.
- Telegram account login, remote discovery, actual bot delivery, OpenAI extraction and FYERS data remain unverified against live accounts. Follow README for opt-in verification. No real-money test or production deployment was performed.

## Before considering live trading

A future separately reviewed release would need documented broker permissions and API terms, applicable SEBI and exchange compliance review, consent and suitability controls, dedicated credential custody and rotation, independently enforced pre-trade limits and account isolation, explicit approval semantics, broker reconciliation and idempotent order handling, a broker-side emergency stop, independent security review, sandbox qualification, incident monitoring and rollback drills. No environment setting activates live orders here.

## Verification on this branch

- Python 3.12, pip check, Ruff lint and format passed. Pytest passed 141 cases with one Starlette TestClient deprecation warning. New tests exercise mocked account polling and encryption, restart deduplication, edits and deletion flags, source states, isolation, review parsing, mocked AI and FYERS, risk and execution modes, observation versus fills, delivery retries and replay resets.
- ESLint, all 10 Vitest cases, the TypeScript and Vite production build, and all seven Chromium Playwright journeys passed. The new journey submits incomplete research and verifies a journal note survives navigation.
- SQLite migration checks passed in pytest. An isolated PostgreSQL 17 instance passed upgrade to head, Alembic schema check, downgrade to 0002 and re-upgrade.
- Docker Compose config validation and Dockerfile checks passed. The image built with the environment CA bundle supplied via the existing build_ca secret after default container trust failed. A disposable read-only container with tmpfs SQLite passed health, login and authenticated signal review. The full Compose stack was not started.
