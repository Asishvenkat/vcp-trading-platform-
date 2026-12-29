# PivotFlow implementation checklist

Base feature/telegram-signals at 0eaa9f9. Preserve the single-operator trust boundary and paper-only execution. Each phase has a separate commit. See git log for hashes and FINAL_IMPLEMENTATION_REPORT.md for acceptance gaps.

1. Audit complete. Existing FastAPI/React desk, scanner, engine, Telegram hub and catalog have regression tests. Catalog has validated uploads, adjustments, calendar and missing-bar diagnostics. FYERS already has rate-limited REST and reconnecting optional SDK. Research and replay depend on demo data. Missing durable experiments, configurable costs, strategy DSL, archives, exports and operational controls. Hub JSON grows without bounds. Proposal currently selectable. Provider secrets and production deployment require external verification.
2. Connect market catalog and history.
3. Extend simulation costs, risk and pending orders.
4. Persist causal historical research and replay.
5. Build multi-timeframe strategies and screens.
6. Isolate historical Telegram imports and unify signals.
7. Extend watchlists and attribution.
8. Add notifications, reporting and dashboard controls.
9. Check security, performance, Docker and operations.
10. Document architecture and run full regression.

Phase 2 · Connect FYERS history to validated catalog and persist research snapshots. 14 passed, 1 warning in 5.38s

Phase 3 · Extend shared paper costs and exposure guards with durable FYERS simulation tickets. 57 passed, 1 warning in 12.07s

Phase 4 · Run and archive next-bar catalog studies and bounded historical replay. 15 passed, 1 warning in 4.24s

Phase 5 · Add versioned strategy groups, multi-frame indicator screening and visual research studio. 5 passed, 1 warning in 8.31s

Phase 6 · Isolate Telegram archives, schedule strategy signals and reject both live preferences. 20 passed, 1 warning in 12.04s

Phase 7 · Integrate watchlists and account controls with portfolio attribution and research. 7 passed, 1 warning in 5.46s

Phase 8 · Provide owner-scoped exports, health widgets and scheduled alert summaries. 8 passed, 1 warning in 5.54s

Phase 9 · Harden dependencies, bound research work and prepare restartable VPS operations. 18 passed, 1 warning in 14.63s

Phase 10 · Completed local regression and documented scope. Ruff, pip check, ESLint, TypeScript and production build passed. 155 Python, 10 Vitest and eight browser tests passed. Dependency rechecks reported no known advisories. Docker image, Compose service health, authenticated smoke tests, PostgreSQL upgrade and rollback, backup and restore passed. See FINAL_IMPLEMENTATION_REPORT.md for exact scope. Next priorities are credentialed provider verification, current calendar review, long-run load testing, retention and pagination, and the remaining UI and simulation limitations listed there. No production deployment.

## Branch consolidation

Merged the FYERS and VCP paper-trading work from `49d084a` into
`feature/platform-completion` at `19dc450`. The Telegram source policy,
signal validation and journal now also cover VCP events from the selected
FYERS feed. Tests exercise alert-only routing, delayed paper fills with
source limits, duplicate ticks, overnight stops and isolation from the demo.
The continuous account and historical studies retain their own timing rules.
See TEST_REPORT.md for the consolidation checks.
