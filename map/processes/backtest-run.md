---
type: process
status: verified
consumes: [../objects/storage/radar-db.md, ../objects/contracts/radar-toml.md, ../objects/strategies/strategy.md]
produces: [../objects/strategies/baseline.md]
description: Run a Python strategy over the design and test periods against 0050, with costs
---

# backtest-run

Replay a strategy's Python version over history, through the same engine
and costs as 0050.

## Input → Movement → Output

A local copy of radar.db, `radar.toml` and `backtest/strategies/<name>.py`
go in. The engine calls `targets` after every close with a point-in-time
view and fills at the next open, for the design and test periods. Out come
Markdown and HTML reports in `backtest/reports/` and rows in `backtest_runs`.

## Why this shape

Honest backtests are a product goal: revenue only after `announced_on`,
companies only once listed, no fills at locked limits, benchmark through
the same engine. A rejected idea is a valid result.

## Steps

1. `cd backtest && python3 -m radar_backtest <name>` (`backtest/README.md`).
2. Load data (`backtest/radar_backtest/data.py:105`), build the strategy
   (`runner.py:23`), run periods (`runner.py:56`, `engine.py:115`).
3. Save results (`backtest/radar_backtest/results.py:64`).
4. Alpha lab variant: `python -m radar_backtest.alpha` writes
   `alpha_results`/`alpha_picks` (`alpha.py:333`), run weekly by daily.yml.

## If you change this

- **Hits:** pinned [baselines](../objects/strategies/baseline.md) (rerun
  `test_baseline.py`); the dashboard's latest backtest panel
  (`internal/site/backtest.go:14`); Alpha page (`internal/alpha/render.go`).
- **Does not hit:** live paper portfolios (Go code).

## Surfaces

| Surface | Role |
|---|---|
| owner, agents | run locally after downloading the database |
| daily.yml | runs the alpha lab |

## See

- Objects: [strategy](../objects/strategies/strategy.md)
- Source: [backtest/README.md](../../backtest/README.md)
