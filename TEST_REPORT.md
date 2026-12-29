# Verification record

All values below refer to local test fixtures. No external trade or notification was sent.

## Consolidation of 49d084a with 19dc450

- Backend passed 180 tests. Ruff lint, formatting and pip dependency checks passed. Starlette emitted one TestClient deprecation warning.
- Frontend passed 10 Vitest tests, ESLint and the TypeScript/Vite production build. All 8 Chromium journeys passed on the completed build. The first browser run overlapped a rebuild and missed the architecture page.
- SQLite upgraded to 0004, passed the metadata check, rolled back to base and upgraded again.
- PostgreSQL 17 migrated a seeded 0003 database to head, passed the metadata check, downgraded to 0003 and upgraded again. The backup restored to a separate database with the seed intact.
- Docker Compose configuration, Dockerfile checks and the production image build passed. App, worker, Redis and PostgreSQL became healthy. The smoke test verified paper execution, demo login, database access, watchlist persistence and manual signal review.

FYERS and Telegram integrations used offline fixtures. No live credentials, real orders or deployments were used.

## Earlier test evidence

| Check | Observed result |
| --- | --- |
| Combined Python suite | 126 passed, 93% statement coverage, one Starlette TestClient deprecation warning |
| Order sizing recheck | 56 engine, backtest and API tests passed after the post-fill exposure fix |
| Background task and provider checks | 28 scheduler, API and broker tests passed, including Redis fallback and redaction |
| Market components | 10 Vitest tests passed on rerun after three timeouts under load. Assertions and timeout settings were unchanged. |
| Client production and lint | TypeScript, Vite production build and ESLint passed |
| Browser checks | All 6 Playwright journeys passed on Chromium with isolated SQLite databases across two runs. Five passed together. The order journey timed out on initial dashboard load and passed on its own rerun. |
| SQLite | Alembic upgrade, metadata comparison, downgrade, re-upgrade, transaction rollback and persistence tested |
| Catalog scale | 2,050 simulated symbols, 518,650 daily candles imported in 27.63 s and ranked in 14.52 s in the initial cloud run |
| PostgreSQL and Redis | PostgreSQL 17 schema upgrade and check passed. The host API connected to PostgreSQL and Redis 7.4, replayed through close, reconciled and tested duplicate catalog uploads and a scan. ARQ processed a scheduled job. A PostgreSQL dump restored into a clean database with the ledger and catalog intact and zero copied sessions. |

Overlapping test subsets are listed separately. The catalog timings describe one run on the development machine. They are not service guarantees.

## Browser journeys

- Buy, reject a duplicate, exit, add a trade note, reconcile the account and sign back in.
- Change and persist a stop setting, start a new session, change speed, play, pause, inspect signals, halt, resume and restore the sample.
- Run a historical period with a holdout, compare all three entry rules and switch between results.
- Check the light theme, mobile menu and routes at a narrow width.
- Inspect a VCP, change overlays and time frames, then check the chart at mobile width.
- Import instrument, daily and five-minute CSVs, observe input validation, inspect missing candles, adjust a split, scan and verify demo isolation.

## Review findings

An independent review found an advance-entry trigger reading a high from before the allowed time window. Another reproduced 50.51% exposure against a 50% cap after fees. Both have regression tests. Broker health checks now occur outside the database lock. Notification failures preserve local alerts, and an unavailable queue does not interrupt replay.

## Visual checks

[Desktop](docs/dashboard.png) · [Mobile](docs/mobile.png) · [Scanner](docs/scanner.png) · [Analysis](docs/analysis.png)

See [README](README.md) for repeatable local commands and [limitations](REMAINING_WORK.md) for the assumptions. The optional FYERS socket SDK was installed separately and constructed offline. Remote FYERS login, live quotes, real Telegram delivery and production deployment were not attempted. The full Docker image build was not verified. The standard build encountered proxy certificate and disk limits. The database and Redis checks used isolated containers and the host application.

## Signal branch update

[Signal verification](SIGNAL_REPORT.md#verification-on-this-branch) supersedes the earlier image-build status. The branch passed 141 backend, 10 client and seven end-to-end tests, PostgreSQL migration checks and a disposable Docker image smoke test.

## Platform branch

See [final implementation report](FINAL_IMPLEMENTATION_REPORT.md#verification-evidence) for current evidence. Supersedes older suite counts and deployment configuration. Python passed 155 tests, Vitest passed 10, and Playwright passed eight. External provider operations still require live verification.
