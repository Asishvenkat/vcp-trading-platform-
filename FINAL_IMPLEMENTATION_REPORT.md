# PivotFlow platform implementation report

Branch `feature/platform-completion` extends `feature/telegram-signals` at `0eaa9f9`. This is a single-operator research and paper simulation release. The browser and API reject both real trading preferences. Previously saved proposal modes are treated as disabled at execution. There is no broker order transport. No external account login, message send, real trade or VPS deployment was performed.

## Implementation map

| Phase | Commit | Changes |
|---|---|---|
| 1 | 9a271ff | Branch audit and persistent checklist |
| 2 | 735d2d1 | Migration 0004, historical snapshot storage and FYERS candle synchronization |
| 3 | 342f1f7 | Charge version and components, spread, simulation tickets, archives, weekly, drawdown and sector checks |
| 4 | e7f5444 | Historical research and prefix replay, performance, comparison and saved runs |
| 5 | bfbf448 | Visual rule groups, versioned strategies, dated profiles, multiple frames and screening |
| 6 | 9ff7587 | Isolated Telegram analysis, scheduled strategy attribution, conflicting and expired signals, disabled live modes |
| 7 | c7fdd65 | Named lists, price alerts, account controls, attribution and exposure |
| 8 | ddb0ab4 | Scheduled summaries, dashboard settings, reporting and service health |
| 9 | 92cd8d7 | Dependency remediation, query bounds, production Compose, backup and HTTPS example |
| 10 | This report's commit | Historical ordering regression, FYERS equity master, walk-forward selection, archive comparison, charts, Architecture page, deployment guide and regression tests |

[README](README.md) explains usage, provider configuration and live verification. [Architecture](ARCHITECTURE.md) describes clocks, data flow and execution assumptions. [Deployment](DEPLOYMENT.md) covers TLS, configuration, credentials, rotation, backup and recovery. [Implementation progress](IMPLEMENTATION_PROGRESS.md) records phase-specific checks.

## Security review

Reviewed authenticated route registration, login throttling and expiry, password-bound session invalidation, origin and custom-header checks, server-side mode validation, Telegram encryption and source checks, order routing, provider URL restrictions, query construction, user-supplied strategy rules, file inputs, spreadsheet exports and operational logging. Declarative comparisons never execute code. Research and signal APIs share an authenticated per-process request budget. New reports are owner-scoped. Spreadsheet formulas and automatic URL conversion are disabled. PDF text is emitted as hexadecimal strings. The optional AI path is review-only. Model mistakes and prompt manipulation are still possible. Secret values are absent from reports and credential checks.

Initial audits identified issues in cryptography, Pillow, Vitest and jsdom dependencies. Updated cryptography and test tooling, replaced the PDF dependency with pypdf and removed its image-processing dependency. Repeated pip-audit on the installed Python environment and npm audit on the client dependency tree reported no known vulnerabilities. This scope excludes optional FYERS socket packages, host software, provider services and base-image OS packages. A clean dependency report does not establish absence of defects.

## Remaining limitations and acceptance gaps

- The connector tests use mocks. Verify authenticated FYERS quotes, public master column layout, licensed historical coverage, optional streaming and recovery, actual Telegram polling, bot delivery and AI responses on authorized accounts. Market capitalization and industry are operator-supplied dated inputs. Calendar holidays and special sessions need official refresh beyond the supplied years. No silent synthetic substitution occurs.
- The existing market-wide VCP scanner remains separate from custom screens, which accept at most 40 stocks. Base frames are 5m and daily. Higher frames aggregate the available prior day or week and can be incomplete. Some metrics such as VCP and cross-sectional RS exist only on the base frame. Indicator periods use documented conventions. Thresholds, joins, entry, exit, stop and target are editable. There is no arbitrary indicator scripting or continuous parameter optimizer.
- Studies use fixed membership, historical OHLC paths, prior-volume caps and sequential fills. They do not simulate exchange queues, order-book impact, auctions or settlement. Open gap handling, missing bars, imperfect data and survivorship can distort results. Known corporate actions inside a study require splitting its range. A replay is a bounded research prefix, not an access-control barrier against operators querying the rest of their own catalog. A new saved snapshot is created on each step. Large runs and long playback require storage monitoring.
- Scheduled scans use stored daily history and must be refreshed by the operator. Strategy BUY signals pass through the shared validation engine. Historical exit conditions drive backtests, while ongoing paper positions use protective exits or manual simulated sells. Latency applies to pending manual FYERS tickets. Automated orders remain immediate simulation attempts. Charge schedules are versioned snapshots, not automatically maintained tax tables. Missing sectors share an unclassified bucket. Risk counters are per virtual account. Pause blocks entries and preserves exits. Continuous account resets require a pause and archive the account first.
- Historical Telegram uses operator-authorized exports, not server-side Telegram backfill. Exports cannot prove authenticity or reconstruct hidden versions. Date matching uses the last supplied edit time and the first subsequent complete 5m bar. Touches, stop-first ambiguity and sampled fills are estimates. Archive statistics are gross per recommendation and separate from net simulated account outcomes. Do not compare them as equivalent returns. Existing polling reconciliation covers a bounded recent window. Remote acknowledgement failures can duplicate notifications.
- The dashboard customization covers status widgets. It does not rearrange all legacy panels. Some advanced evidence, configuration and analytics are displayed as structured details. Search, pagination and chart controls differ by page. The UI does not replace the server secret manager, backup schedule or retention administration. Provider configuration flags indicate presence, not verified availability. Report filters apply to matching event data. Aggregates and saved experiments may use their entire original range. PDFs are short ASCII previews.
- One operator per private deployment. No distributed multi-tenant service, rolling upgrade automation, automatic record deletion, encrypted off-host replication, hosted monitoring or independent security certification. The hub and ledger still store JSON histories. Large archives can hold the desk write lock, and several history views load entire collections. Periodic jobs depend on the single web process and provider availability. Long-duration load, failover, VPS TLS, third-party integrations and remote CI execution require separate verification.

## Verification evidence

| Area | Result |
|---|---|
| Python | 155 pytest cases passed, including upgrade and rollback, fresh and stale data, strategy versions, prefix replay, same-open order independence, synthetic regressions, historical import isolation, latency, account guards, conflict, expiry, formula protection and PDF parsing |
| Tooling | Ruff lint and format, pip check, ESLint and TypeScript passed |
| Frontend | 10 Vitest cases passed. Vite production build succeeded |
| Browser | Eight Playwright journeys passed in Chromium, including the new study, replay, CSV download, health and architecture workflow |
| Dependency audits | Zero known issues reported after remediation by npm audit and pip-audit |
| Containers | Compose configuration and Dockerfile checks passed. The Node 24 and Python 3.12 image built using the existing build_ca secret and the environment's trusted CA bundle |
| Database | SQLite regression suite passed. PostgreSQL 17 upgraded from 0003 with a seeded instrument. Alembic schema check found no drift. Downgrade to 0003 and re-upgrade passed. The backup script produced a custom-format dump and pg_restore preserved the seeded value in a separate database |

The Python suite emitted a Starlette TestClient deprecation warning. Vite reported that the dashboard imports Reports statically, so lazy loading that same module does not split it into a separate chunk. Neither warning failed a check. The tests used disposable databases and did not access operator history.

The disposable Compose stack reached healthy status for PostgreSQL, Redis, the application and the ARQ worker. The smoke test checked the paper-only health response, signed in, read authenticated health, saved and retrieved a watchlist result, and verified that an incomplete manual recommendation entered Review. Temporary test services and volumes were removed.
