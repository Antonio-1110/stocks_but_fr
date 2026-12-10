---
type: process
status: verified
consumes: [../objects/storage/data-release.md, ../objects/contracts/radar-toml.md]
produces: [../objects/storage/radar-db.md, ../objects/storage/state-db.md, ../objects/dashboard/page.md]
description: The hourly workflow that restores, collects, validates, saves, alerts, renders and deploys
---

# daily-run

Restore both databases, collect, validate, save, send alerts, render and
deploy, every hour.

## Input → Movement → Output

The private release's `radar.db.gz` and `state.db.gz`, plus `radar.toml`
and API secrets, go in. The run collects new data, trades paper portfolios
and queues alerts, then saves both databases back before anything is sent
or published. Out come updated release assets, Telegram messages, a monthly
review issue on the 1st, and the Pages site.

## Why this shape

Every order here prevents a past incident: validate before save so a bad
collect can't overwrite good data (#44); save state before Telegram so a
failed save can't repeat an alert (#47); upload as `.new` then rename so the
release is never empty (#49). Runs never overlap (concurrency group `daily`)
because two would race on the database asset.

## Steps

1. Tests (`test.yml` via `workflow_call`) must pass (`.github/workflows/daily.yml:39`).
2. Check the data repo is private and the token exists (`daily.yml:70`).
3. Build `radar`; restore `radar.db` (`:101`) and `state.db` (`:162`).
4. `radar collect`: the collectors in order, alerts only queued (`:190`).
5. `radar validate`: hard checks stop the run here (`:202`).
6. Alpha lab, weekly, failure allowed (`:216`).
7. Save database and state to the release, rotate dated copies (`:231`).
8. Copy pinned snapshots (`:320`).
9. `radar notify` sends Telegram (`:339`), then save state again (`:345`).
10. Start the next run if a backfill is incomplete (`:376`).
11. `radar render` (`:388`); monthly review issue on the 1st (`:394`).
12. Deploy `public/` to Pages, shared `pages` concurrency group (`:418`).

## If you change this

- **Hits:** the data release layout; watch.yml (it watches this workflow by
  name); README rollback steps; the order guarantees above.
- **Does not hit:** publish.yml, except through the shared `pages` group.

## Surfaces

| Surface | Role |
|---|---|
| GitHub Actions schedule `17 * * * *` (Taipei TZ) | triggers |
| secrets `DATA_TOKEN`, `FINMIND_TOKEN`, `TELEGRAM_*`, `ANTHROPIC_API_KEY` | inputs |
| [run-watch](run-watch.md) | watches it |

## See

- Objects: [radar step](../objects/contracts/radar-step.md), [paper portfolio](../objects/strategies/paper-portfolio.md), [alerts](../objects/dashboard/alerts.md)
- Source: [.github/workflows/daily.yml](../../.github/workflows/daily.yml)
