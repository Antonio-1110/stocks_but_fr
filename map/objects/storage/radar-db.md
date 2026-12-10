---
type: object
cluster: storage
universe: live
status: verified
entity: internal/store/store.go
description: Market database data/radar.db, the only contract between Go and Python
---

# Market database (radar.db)

`data/radar.db`: every market table the collectors write and the backtester
reads. Called "the database" everywhere; distinct from [state.db](state-db.md).

## Why this shape

Go collects, Python backtests, and they never import each other: one SQLite
file is the whole interface. It can be rolled back to an older snapshot
without touching paper trades, which is why trade state lives elsewhere.

## Shape

- Core tables in `internal/store/store.go:24`: `companies`, `prices`,
  `monthly_revenue`, `institutional_flows` (see [shared schema](../contracts/shared-schema.md)).
- Each collector creates its own tables with `CREATE TABLE IF NOT EXISTS`
  in its package: `tw_*` (internal/market/tw/...), `us_*`
  (`internal/market/us/collect.go:20`), `corporate_events`
  (`internal/calendar/calendar.go:47`), `pm_*`
  (`internal/narratives/markets.go:35`).
- Bookkeeping: `source_runs` (`internal/health/health.go:22`), `snapshots`
  (`internal/validate/validate.go:29`).
- Written by Python: `backtest_runs` (`backtest/radar_backtest/results.py:14`),
  `alpha_results`, `alpha_picks` (`backtest/radar_backtest/alpha.py:60`).
- Opened in WAL mode with state.db attached: `internal/store/store.go:78`.

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** every market table above
- **owned-by:** [data release](data-release.md) between runs
- **joins:** [state.db](state-db.md) via `ATTACH ... AS state` on every connection
- **looks-like-but-is-not:** state.db. Paper and alert tables are not here
  (moved out in #46; `store.MoveToState`, `internal/store/store.go:131`).

## If you change this

- **Hits:** `radar validate` row-count checks (`internal/validate/validate.go:41`:
  core tables must not shrink); Python readers in `backtest/radar_backtest/data.py:105`;
  [baselines](../strategies/baseline.md) if a change alters history; the
  daily save step's `quick_check`.
- **Does not hit:** state.db, the paper ledger, alert dedup.

## Surfaces

| Surface | Role |
|---|---|
| `radar collect` | writes |
| `radar validate`, `radar render`, `radar health` | read |
| backtester, alpha lab | read; write their own result tables |

## See

- Source: [internal/store/store.go](../../../internal/store/store.go)
