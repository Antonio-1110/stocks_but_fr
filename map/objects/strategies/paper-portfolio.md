---
type: object
cluster: strategies
universe: live
status: verified
entity: internal/paper/paper.go
description: A forward-traded NT$5M paper book per live strategy, with orders, equity and an append-only ledger
---

# Paper portfolio

One book per name in `[paper] strategies`, trading forward on live data
after real fees and tax, next to the same money in 0050. Nothing places a
real order (`internal/paper/paper.go:1`).

## Why this shape

Picks, once made, must never change, even if market data is rolled back.
So books live in [state.db](../storage/state-db.md), every fill is also
written to an append-only ledger, and the run reconciles the two.

## Shape

- Tables: `paper_portfolios`, `paper_positions`, `paper_orders`
  (pending → filled | skipped), `paper_equity`, `paper_blocked`
  (`internal/paper/paper.go:44`); `paper_ledger` with a no-update trigger
  (`internal/paper/ledger.go:18`), reconciled at `ledger.go:181`.
- Signal on the close of the last fully collected day; fill at the next
  open, sells first; no buy at locked limit-up, sell waits at limit-down
  (`internal/paper/paper.go:288`, `[limits.tw]`).
- Capital `[paper] initial_capital`, benchmark `[paper] benchmark` (`radar.toml:76`).
- Pages: `paper.html` and `paper-<name>.html` (`internal/paper/render.go:40`);
  monthly review `internal/paper/review.go:95`.

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** paper_* tables
- **owned-by:** `internal/paper/`
- **joins:** [strategy](strategy.md) (its `decide`), [radar.toml](../contracts/radar-toml.md),
  [revenue momentum ranking](revenue-momentum-ranking.md), narratives signals
  (`internal/paper/narrative.go:54`)
- **looks-like-but-is-not:** a backtest. It starts on its first run and
  never replays history.

## If you change this

- **Hits:** fill logic is shared by every portfolio; the ledger reconcile;
  the Paper pages; `radar review` and the monthly review issue.
- **Does not hit:** radar.db; the backtester; past orders (append-only).

## Surfaces

| Surface | Role |
|---|---|
| `radar collect` (paper step) | writes |
| `radar render`, `radar review` | read |
| owner | reads Paper pages and the monthly issue |

## See

- Source: [internal/paper/paper.go](../../../internal/paper/paper.go)
