---
type: object
cluster: strategies
universe: live
status: verified
entity: backtest/strategies/
description: A trading rule, which exists as up to three separate implementations that must agree
---

# Strategy

A rule for picking stocks. In code it is up to three things that share a
name and must agree: a Python file in `backtest/strategies/<name>.py`, a
`[strategy.<name>]` section in `radar.toml`, and (only if it trades on
paper) a Go type with a `decide` method in `internal/paper/`.

## Why this shape

The backtester is Python (pandas, research speed); the daily paper run is
Go (one binary, no Python in the collect path). So a strategy that goes
live is written twice, against one shared config section. The Go comment
names the Python file it follows and lists any deliberate difference
(e.g. `internal/paper/strategies.go:17`).

## Shape

- Python: `make(params, settings)` returns an object with `targets(view)`
  (`backtest/radar_backtest/engine.py:38`, contract in `backtest/README.md`).
  Loaded by name in `backtest/radar_backtest/runner.py:23`.
- Go: `strategyFor` maps the name to a type (`internal/paper/paper.go:200`);
  types live in `internal/paper/strategies.go` (revenue momentum, cycle
  bottom), `active.go` (record revenue, breakout, window dressing, pullback,
  near high, cheap momentum), `narrative.go`, `allocation.go`.
- Live on paper: the names in `[paper] strategies` (`radar.toml:70`).
- Backtest-only (leftover): `dca`, `foreign_flow` variants, `swing`,
  `short_squeeze`, `foreign_climb`, `revenue_surprise`; `breakout` and
  `pullback` still have Go code but were retired from paper (#101).
- Results notes per strategy: `docs/*-results.md`, `docs/strategy-research.md`.

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** its `[strategy.<name>]` section
- **owned-by:** one GitHub issue per strategy (named in the radar.toml comment)
- **joins:** [paper portfolio](paper-portfolio.md), [baseline](baseline.md),
  [revenue momentum ranking](revenue-momentum-ranking.md)
- **looks-like-but-is-not:** an alert rule. Alerts have their own list in `[alerts] rules`.

## If you change this

- **Hits:** the other implementation (Python ↔ Go) and its tests
  (`backtest/tests/test_*.py`, `internal/paper/*_test.go`); its baseline if
  pinned; its live paper portfolio's behaviour from the next run.
- **Does not hit:** recorded paper fills or the ledger (append-only); other
  strategies, unless it shares the revenue momentum ranking.

## Surfaces

| Surface | Role |
|---|---|
| backtester | runs the Python version |
| paper step | runs the Go version |
| Paper pages | show its rules text (`internal/paper/render.go:114`) |

## See

- Source: [internal/paper/paper.go](../../../internal/paper/paper.go)
