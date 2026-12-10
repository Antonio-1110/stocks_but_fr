---
type: process
status: verified
consumes: []
produces: []
description: watch.yml opens a run-failure issue and Telegram message when daily or publish fails or stalls
---

# run-watch

Tell the owner when `daily` or `publish` fails, or when `daily` stops
running.

## Input → Movement → Output

Finished runs of `daily` and `publish`, and a 6-hourly schedule, go in. A
failure opens (or comments once a day on) an issue labelled `run-failure`
assigned to the owner; a later success closes it; the watchdog flags no
successful daily run in 30 hours. Out come the issue and best-effort
Telegram messages.

## Why this shape

Daily runs failed for four days in November without anyone noticing (#79,
#80). Issues hold only job names, times and the run link, nothing from the
private database.

## Steps

1. Triggered by `workflow_run` or cron `41 */6 * * *` (`.github/workflows/watch.yml:21`).
2. Check the run and open, comment on or close the issue (`watch.yml:50`).

## If you change this

- **Hits:** renaming `daily` or `publish` workflows silently breaks the watch.
- **Does not hit:** the alerts package (separate Telegram code).

## Surfaces

| Surface | Role |
|---|---|
| owner | gets the issue (email) and Telegram |

## See

- Objects: [alerts](../objects/dashboard/alerts.md) (looks similar, is separate)
- Source: [.github/workflows/watch.yml](../../.github/workflows/watch.yml)
