---
type: object
cluster: strategies
universe: live
status: verified
entity: internal/alerts/momentum.go
description: The Go revenue momentum ranking and revenue-readiness gate, shared by alerts and paper
---

# Revenue momentum ranking (Go)

`alerts.RevenueMomentum` (`internal/alerts/momentum.go:315`) and the
revenue-coverage gate `alerts.RevenueReady` (`internal/alerts/coverage.go:15`).
Lives in the alerts package, but paper portfolios depend on it.

## Why this shape

The Telegram alert and the paper portfolio must pick the same names from
the same data, so the ranking was written once and paper imports it. The
gate stops both from acting on a month only part of the market has filed
(#37, `[revenue] min_coverage`).

## Shape

- Ranking: entry filters and score from `[strategy.revenue_momentum]`.
- Used by paper: `internal/paper/strategies.go:42`, `:50` (revenue_momentum,
  revenue_momentum_foreign), `:210` (cycle bottom gate),
  `internal/paper/active.go:188` (record revenue gate).
- Used by alerts: rule `revenue_momentum` in `internal/alerts/alerts.go`.
- Python counterpart (separate code): `backtest/strategies/revenue_momentum.py:59`.

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** the live revenue momentum order
- **owned-by:** `internal/alerts/`
- **joins:** [strategy](strategy.md), [paper portfolio](paper-portfolio.md), [alerts](../dashboard/alerts.md)
- **looks-like-but-is-not:** the Python strategy. A change to one does not
  change the other.

## If you change this

- **Hits:** four paper portfolios (revenue_momentum, revenue_momentum_foreign,
  cycle_bottom and record_revenue through the gate), the Telegram
  revenue_momentum rule, `internal/alerts/alerts_test.go`, `internal/paper/*_test.go`.
  An issue whose Files list is `internal/alerts/` reaches paper through this.
- **Does not hit:** backtest results; the `unpriced` alert rule (ranked by
  `internal/site/unpriced.go:14` through `site.LoadTW`).

## Surfaces

| Surface | Role |
|---|---|
| alerts step | reads ranking |
| paper step | reads ranking and gate |

## See

- Source: [internal/alerts/momentum.go](../../../internal/alerts/momentum.go)
