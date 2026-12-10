---
type: object
cluster: storage
universe: live
status: verified
entity: internal/store/store.go
description: State database data/state.db for paper trades, alerts, ratings; never rolled back
---

# State database (state.db)

`data/state.db`, attached to every connection as schema `state`. Holds what
must never rewind: paper portfolios, alert memory, ratings.

## Why this shape

Rolling market data back to fix a bad collect must not re-run trades or
resend alerts (PRODUCT.md decisions; #46). So state is a separate file,
saved separately, and saved before Telegram goes out.

## Shape

- `StateFile = "state.db"` next to radar.db: `internal/store/store.go:74`.
- Tables are created as `state.<name>` by their own package:
  - paper: `paper_portfolios`, `paper_positions`, `paper_orders`,
    `paper_equity`, `paper_blocked` (`internal/paper/paper.go:44`),
    `paper_ledger`, append-only by trigger (`internal/paper/ledger.go:18`)
  - alerts: `alert_state`, `alert_rules`, `alert_outbox` (`internal/alerts/alerts.go:32`)
  - ratings: `ratings`, `rating_outcomes`, `rating_runs` (`internal/ratings/ratings.go:26`)
  - `narrative_scans` (`internal/narratives/markets.go:58`)

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** the tables above
- **owned-by:** [data release](data-release.md) (`state.db.gz`, `state.prev.db.gz`)
- **joins:** [radar.db](radar-db.md), queried together, tables named unqualified
- **looks-like-but-is-not:** a backup of radar.db. It has no market data.

## If you change this

- **Hits:** the restore step, which stops the run if state is missing
  (`.github/workflows/daily.yml:162`); [paper portfolio](../strategies/paper-portfolio.md)
  history (picks must never change once made); alert dedup.
- **Does not hit:** `radar validate` (it checks radar.db only); snapshots.

## Surfaces

| Surface | Role |
|---|---|
| paper, alerts, ratings, narratives steps | write |
| `radar render`, `radar review`, `radar notify` | read (notify marks sent) |

## See

- Source: [internal/store/store.go](../../../internal/store/store.go)
