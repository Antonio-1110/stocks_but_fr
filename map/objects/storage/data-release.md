---
type: object
cluster: storage
universe: live
status: verified
entity: .github/workflows/daily.yml
description: The private release that holds the databases between runs, plus dated and pinned snapshots
---

# Data release (stocks_but_fr-data, tag `data`)

The release tagged `data` on the private repo `stocks_but_fr-data`. Its
assets are where both databases live between runs. The repo's file view
shows only a README; the data is in the release assets.

## Why this shape

GitHub Actions has no disk between runs and git history must not grow with
a 400 MB file. A release asset is free and replaceable. It is private so
paper trades and collected data aren't published (decided 2026-10-15).

## Shape

- Assets: `radar.db.gz`, `radar.prev.db.gz`, `state.db.gz`,
  `state.prev.db.gz`, `manifest.json`, dated `radar-YYYY-MM-DD.db.gz`
  (kept 7 days) and any snapshot a baseline pins (`.github/workflows/daily.yml:29`, `:231`).
- Upload as `*.new`, then rename, so a failed upload never leaves the
  release empty; state is swapped before the database (`daily.yml:267`).
- Pinned snapshots: any `.snapshot.asset` in `backtest/baselines/*.json`
  is never deleted (`daily.yml:306`).
- Access: Actions secret `DATA_TOKEN`; the run stops if the token is
  missing or the repo turns public (`daily.yml:70`).

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** saved copies of [radar.db](radar-db.md) and [state.db](state-db.md)
- **owned-by:** the private repo (outside this tree)
- **joins:** [baselines](../strategies/baseline.md) by asset name
- **looks-like-but-is-not:** a software release.

## If you change this

- **Hits:** [daily run](../../processes/daily-run.md) restore and save steps,
  [publish on push](../../processes/publish-on-push.md) download step,
  README rollback steps, `backtest/tests/test_baseline.py` download line.
- **Does not hit:** Go or Python code; both only see local `data/` files.

## Surfaces

| Surface | Role |
|---|---|
| daily.yml | reads and writes |
| publish.yml | reads |
| owner, agents with access | download to inspect or backtest |

## See

- Source: [.github/workflows/daily.yml](../../../.github/workflows/daily.yml)
