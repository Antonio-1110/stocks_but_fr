---
type: object
cluster: strategies
universe: live
status: verified
entity: backtest/baselines/
description: Pinned backtest results on one named snapshot; a regression test fails if they drift
---

# Baseline

`backtest/baselines/<strategy>.json` (+ `.md`): what a strategy returned on
one pinned data snapshot. Exists for `revenue_momentum` and `cycle_bottom`.

## Why this shape

A change to the engine, costs or a strategy that moves headline numbers
must be noticed and recorded, not slip in (#50, #61). Pinning the exact
snapshot (asset name + sha256) makes the rerun reproducible.

## Shape

- JSON: `strategy`, `snapshot.{id, collected_by, asset, gz_sha256, revenue_coverage}`,
  results per period (`backtest/baselines/revenue_momentum.json:1`).
- Test: `backtest/tests/test_baseline.py:1` (needs the 400 MB snapshot; not in CI).
- The daily save never deletes a snapshot a baseline names
  (`.github/workflows/daily.yml:306`).
- Open issue #100: re-record the cycle bottom baseline with no stop loss.

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** the pinned numbers
- **owned-by:** `backtest/`
- **joins:** [data release](../storage/data-release.md) by asset name,
  [strategy](strategy.md)
- **looks-like-but-is-not:** the `backtest_runs` table (every run's latest
  result, shown on the dashboard).

## If you change this

- **Hits:** which snapshot the daily cleanup keeps; the regression test.
- **Does not hit:** live paper portfolios; the dashboard.

## Surfaces

| Surface | Role |
|---|---|
| test_baseline.py | reads |
| daily.yml save step | reads asset names |

## See

- Source: [backtest/baselines/](../../../backtest/baselines/)
