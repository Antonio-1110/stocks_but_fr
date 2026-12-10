---
type: object
cluster: contracts
universe: live
status: verified
entity: internal/store/store.go
description: The four core tables and Go model types that Go writes and Python reads
---

# Shared schema (core tables + model types)

The four tables in `internal/store/store.go:24` and their Go structs in
`internal/model/model.go`. This is the agreement between the Go collectors
and the Python backtester.

## Why this shape

Dates are `TEXT 'YYYY-MM-DD'`, empty string means unknown
(`internal/store/store.go:21`), so both languages parse them the same way.
`monthly_revenue.announced_on` exists so the backtest only sees a figure
after it was public (point-in-time; PRODUCT.md).

## Shape

- `companies (market, ticker)`: name, industry, exchange, listed_on, delisted_on
- `prices (market, ticker, date)`: open/high/low/close, adj_close, volume, turnover.
  A NULL open means "no open" (emerging-board days, #57).
- `monthly_revenue (market, ticker, month)`: revenue, yoy_pct, mom_pct, announced_on.
  First-stored figure is kept; later changes go to `tw_revenue_revisions`
  (`internal/market/tw/revenue/revenue.go:50`, #64).
- `institutional_flows (market, ticker, date)`: foreign_net, trust_net, dealer_net
- Go types: `internal/model/model.go:13` (Company), `:24` (Price),
  `:39` (MonthlyRevenue), `:51` (InstitutionalFlow).
- Python reader: `backtest/radar_backtest/data.py:105` (`load`) and
  `PointInTime` (`data.py:45`).

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** column names and meanings both sides rely on
- **owned-by:** [radar.db](../storage/radar-db.md)
- **joins:** [radar.toml](radar-toml.md) (`[revenue]` deadline and coverage rules)
- **looks-like-but-is-not:** the `tw_*` side tables. Those belong to one
  collector each and are not part of the contract unless Python reads them.

## If you change this

- **Hits:** `internal/model/` (shared file, additive edits only per
  AGENTS.md), every collector that writes the table, `data.py`,
  `radar validate` row counts, Python test fixtures (`backtest/tests/fixture.py`),
  [baselines](../strategies/baseline.md).
- **Does not hit:** state.db tables; page templates (they read through
  their own packages' queries).

## Surfaces

| Surface | Role |
|---|---|
| tw, revenue, flows collectors | write |
| site, alerts, paper, ratings, backtester | read |

## See

- Source: [internal/store/store.go](../../../internal/store/store.go)
