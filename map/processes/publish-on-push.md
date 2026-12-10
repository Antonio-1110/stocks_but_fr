---
type: process
status: verified
consumes: [../objects/storage/data-release.md]
produces: [../objects/dashboard/page.md]
description: Every push to main re-renders the site from the last saved databases and deploys it
---

# publish-on-push

Render the dashboard from the last saved databases and deploy it, without
collecting, on every push to `main`.

## Input → Movement → Output

A push to `main` and the latest `radar.db.gz` and `state.db.gz` from the
release go in. The workflow tests, builds, and runs `radar render` only.
The Pages site comes out, a few minutes after the push.

## Why this shape

Site changes go live without waiting for the next hourly collect. It never
writes the release, so it can't damage data.

## Steps

1. Tests (`.github/workflows/publish.yml:18`).
2. Build, download database (`:47`) and state (`:78`).
3. `radar render` (`:91`).
4. Deploy, sharing the `pages` concurrency group with daily (`:98`).

## If you change this

- **Hits:** every push to main publishes, including doc-only pushes.
- **Does not hit:** the data release; paper state; alerts.

## Surfaces

| Surface | Role |
|---|---|
| any agent pushing to main | triggers |
| [run-watch](run-watch.md) | watches it |

## See

- Objects: [dashboard page](../objects/dashboard/page.md)
- Source: [.github/workflows/publish.yml](../../.github/workflows/publish.yml)
