---
type: process
status: verified
consumes: [../objects/storage/radar-db.md, ../objects/contracts/radar-toml.md, ../objects/strategies/revenue-momentum-ranking.md]
produces: [../objects/strategies/paper-portfolio.md]
description: The last collect step fills pending paper orders, signals new ones, and marks each book
---

# paper-step

Fill yesterday's paper orders at today's open, decide new orders on the
latest close, and mark every book.

## Input → Movement → Output

Fresh prices in radar.db, each book from state.db and `[paper]` settings go
in. For each live strategy: fill pending orders (sells first), ask its
`decide` for new orders once a new day is fully collected, save, reconcile
the ledger. Out come updated paper_* rows in state.db.

## Why this shape

Signal on a close, fill at the next open, so there is no look-ahead
(PRODUCT.md). A day counts as collected only at `[paper] min_coverage`, so a
half-collected day can't trigger trades.

## Steps

1. Load a price window (`internal/paper/paper.go:163`).
2. For each name in `[paper] strategies`, `strategyFor` (`:200`) then `step` (`:241`).
3. `fill` pending orders and the benchmark (`:288`, `:416`).
4. `decide` on the latest close if it is new (`:263`).
5. `save` and `reconcile` with the ledger (`:580`, `internal/paper/ledger.go:181`).

## If you change this

- **Hits:** every portfolio at once (fill and save are shared); Paper pages;
  the monthly review.
- **Does not hit:** backtests; alerts.

## Surfaces

| Surface | Role |
|---|---|
| `radar collect` | runs it last |

## See

- Objects: [paper portfolio](../objects/strategies/paper-portfolio.md), [strategy](../objects/strategies/strategy.md)
- Source: [internal/paper/paper.go](../../internal/paper/paper.go)
