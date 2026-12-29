# Import and scan a stock universe

Open **Market overview → Data catalog** after signing in. The catalog uses its own instrument and candle tables. Imports and catalog scans leave the simulated quotes, watchlist, orders and replay unchanged. Keep the source files so you can reproduce or correct a dataset.

1. Select **NSE universe**, then upload a UTF-8 CSV or paste text. The NSE equity list can use `SYMBOL`, `NAME OF COMPANY` and `SERIES`. When a series column is present, only `EQ` rows are imported. A smaller custom file can use these columns.

   ```csv
   symbol,name,sector
   EXAMPLE,Example Ltd,Technology
   ```

2. Import **Daily candles** for registered symbols. Prices are in rupees. Use unadjusted OHLC and whole-share volume. The examples in this guide are synthetic.

   ```csv
   symbol,time,open,high,low,close,volume
   EXAMPLE,2025-11-03,98,101,97,100,1200000
   EXAMPLE,2025-11-04,100,102,99,101,1350000
   ```

3. Optionally import **5-minute candles**. Time denotes the candle **close** in Asia/Kolkata. A regular session runs from 09:15 to 15:30 with 75 five-minute closes, starting at 09:20. Explicit time zone offsets are converted to Indian time.

   ```csv
   symbol,time,open,high,low,close,volume
   EXAMPLE,2025-11-04T09:20,100,101,99,100.5,23000
   EXAMPLE,2025-11-04T09:25,100.5,101,100,100.8,14000
   ```

4. Review the symbol and its date range. Check any missing or stale candles against your source. Reimport just the corrected rows. Each upload runs in a single transaction. The key is symbol, interval and close time. Identical rows within one upload collapse to one record. Conflicting duplicates or invalid rows reject the entire upload. A later upload updates existing keys and preserves all others. Split files larger than 8 MiB or 50,000 data rows, keeping a header in every file.
5. Enter split or dividend factors only for raw data. For a two-for-one split, enter a price factor of `0.5` and volume factor of `2`. The change applies to candles **before** the ex-date, only when the analysis cutoff reaches that date. Combine all actions on one ex-date into one pair of factors. Entering both factors as `1` clears the adjustment. Raw candles remain available.
6. Choose **Scan catalog** to run current scanner settings on daily candles. With the two example rows above, expect a rejection for insufficient history. Provide at least 252 trading sessions per symbol by default, and 253 to measure the full trailing annual return. Include a broad peer group for meaningful relative strength. Review the as-of date because the newest available historical observation may be old. Symbols missing the latest observed session in the universe are rejected. Internal gaps are reported by the quality check and are never imputed.

## HTTP interface

Use the authenticated user session cookie. Every POST requires the `X-Pivot: app` header. CSV bodies use `Content-Type: text/csv` and JSON bodies use `application/json`. Paths below are relative to `/api/catalog`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `?offset=0&limit=100` | Instruments, sectors, action factors, counts and last update per interval. Limit 500. |
| POST | `/universe` | Import the instrument CSV. |
| POST | `/candles?interval=1d` | Import OHLCV. Use `5m` for five-minute data. |
| GET | `/EXAMPLE/candles?interval=1d&raw=true` | Latest 500 candles in ascending order. Optional `start`, `end` and `limit` up to 5,000. Adjusted by default. |
| GET | `/EXAMPLE/quality?interval=5m&start=2025-11-04&end=2025-11-04` | Expected and observed counts, freshness and first 100 missing close times. Default range is the last 30 calendar days. |
| POST | `/adjust` | Supply `{"symbol":"EXAMPLE","ex_date":"2025-11-06","price_factor":0.5,"volume_factor":2}`. |
| POST | `/scan?as_of=2025-11-04` | Send `{}` for default scanner thresholds or a scanner configuration object. Returns each symbol with scores, levels, status and reasons. |

Ranges use inclusive ISO dates. The quality check compares completed closes only, skipping exchange closures. The offline calendar includes explicit cash-market holidays for 2023–2026 and selected special sessions. Update `backend/app/calendar_nse.py` using [NSE notices](https://www.nseindia.com/resources/exchange-communication-holidays) for schedule changes. Outside these years it assumes ordinary weekdays.

## Interpreting a scan

- Relative strength ranks the average of available 63, 126, 189 and 252-session returns across the supplied universe. Stocks with fewer than 63 past sessions receive zero. A high score alone never overrides a failed condition.
- The default trend checks use the 50, 150 and 200-day averages, a rising 200-day average over 20 days, prior appreciation from a 126-session low to the first swing high, the trailing 252-day high and 20-session average traded value.
- Within the default 75-day base, a swing needs three observed sessions on each side. The highest confirmed resistance starts the sequence. Each completed peak-to-trough pullback must shrink. The last completed peak is the pivot. A positive distance means the price is still below resistance.
- Volume dry-up compares the last five sessions with the preceding 25. Volatility compares ten-session mean true range against the preceding 30. A close above resistance uses the previous session’s base ratios so breakout volume cannot mask a dry-up. A daily close above the pivot is a scanner classification. Simulated entries separately require an eligible prior setup, the selected entry rule, price, liquidity, spread and account risk checks.
