# Boundaries and remaining work

> Historical baseline. For current scope see [the platform report](FINAL_IMPLEMENTATION_REPORT.md).

## Deliberate safety boundaries

- The only order destination is the paper ledger. FYERS history, authentication and market data are isolated. There is no live toggle. A future real-money project would need separate explicit authorization, registered static IP and compliance checks, valid authentication, protective-order verification, risk validation and reconciliation with a broker. None of that is enabled here.
- This is a local, single-operator application. Automatic demo login is for private use. Multi-user isolation, durable audit retention, distributed session throttling and production operations are outside this build. Do not expose a demo instance to the public internet.

## Simulation assumptions

- The default session is a fixed synthetic day. Historical intraday paths and same-time volume profiles are modelled. Level 2 queues, partial executions across venues, tax lots, settlement delays, exchange price bands, actual broker charges and opening auctions are not simulated.
- The sample portfolio uses example historical trades. Its P&L illustrates the UI. Research uses a fixed universe with possible survivorship bias. Holdout tests cannot validate performance on actual market data.
- The imported catalog supports independent as-of screening and adjustments. It does not replace the 60-stock synthetic replay or historical research universe. Integrating licensed, point-in-time membership and real intraday history into research would require a separate ingestion and alignment policy.
- The offline exchange calendar covers the included 2023–2026 holiday tables and selected special sessions. Check new circulars before using other dates. The configurable regular maintenance times may need adjustment for special sessions. Missed wall-clock jobs are not backfilled. The demonstration history job refreshes the local cache.
- FYERS and Telegram require user-supplied credentials. Connection tests use mocks. Production provider behavior, subscription entitlements and delivery were not verified against external accounts. The data socket requires the optional SDK. See BROKERS.md.
- The paper ledger and last 500 audit events are saved together. Large accounts would benefit from a normalized journal, pagination and archival. Individual research results are temporary. Use the paper journal for persistent notes.
