---
type: object
cluster: contracts
universe: live
status: verified
entity: cmd/radar/main.go
description: The step list in cmd/radar/main.go; order and fail-soft rules for collect and render
---

# Radar step (collectors and renderers)

A `step` in `cmd/radar/main.go:35`: a name plus
`func(ctx, config.Config, *store.Store) error`. `radar collect` runs the
`collectors` list, `radar render` runs `renderers`; each package adds one line.

## Why this shape

Fail soft: a failing collector is logged and skipped so the rest of the run
still happens (AGENTS.md, collectors must be polite). Only `validate` stops
the run (`cmd/radar/main.go:89`), because it guards the publish.

## Shape

- `collectors` (`cmd/radar/main.go:41`), order matters: tw-prices → tw-master
  → tw-revenue → tw-flows → tw-margin → tw-valuation → tw-calendar →
  us-prices → ratings → alerts → narratives → paper.
- `renderers` (`cmd/radar/main.go:59`): site first (copies `web/static/style.css`
  that every later page reuses), then calendar, paper, health, alpha, us,
  ratings, narratives, allocation.
- Other commands: `validate`, `notify`, `review`, `health` (`cmd/radar/main.go:85-101`).
- Every collect step's outcome goes to `source_runs` (`internal/health/health.go:33`).

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** run order
- **owned-by:** `cmd/radar/main.go` (shared file: wiring only, add a line)
- **joins:** [daily run](../../processes/daily-run.md), [dashboard page](../dashboard/page.md)
- **looks-like-but-is-not:** a scheduler. Workflows decide when; this decides order.

## If you change this

- **Hits:** anything later in the list that reads what an earlier step
  wrote: ratings and alerts need fresh prices, paper needs alerts' ranking
  code and narratives' signals; the Health page's step list.
- **Does not hit:** the Python backtester (not a step; called from daily.yml).

## Surfaces

| Surface | Role |
|---|---|
| daily.yml, publish.yml, compose.yaml | run commands |

## See

- Source: [cmd/radar/main.go](../../../cmd/radar/main.go)
