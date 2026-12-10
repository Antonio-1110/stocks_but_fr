---
type: object
cluster: dashboard
universe: live
status: verified
entity: internal/site/site.go
description: A static dashboard page: one Go package renders it from its own embedded template
---

# Dashboard page

One HTML file in `public/`, rendered by `radar render` and deployed to
GitHub Pages. Each page belongs to the package that owns its data, with its
template embedded next to it.

## Why this shape

No live backend (AGENTS.md stack). Each package renders its own page so a
new feature's issue can own its page without editing another package's
files. The cost: the nav bar is copied into every template.

## Shape

| Page | Package and template |
|---|---|
| `index.html` (Overview), `screener.html` | `internal/site/site.go:50`, `web/templates/` |
| `calendar.html` | `internal/calendar/templates/calendar.html` |
| `paper.html`, `paper-<name>.html` | `internal/paper/templates/paper.html` |
| `health.html` | `internal/validate/templates/health.html` |
| `alpha.html` | `internal/alpha/templates/alpha.html` |
| `us.html` | `internal/market/us/templates/us.html` |
| `ratings.html` | `internal/ratings/templates/ratings.html` |
| `narratives.html` | `internal/narratives/templates/narratives.html` |
| `allocation.html` (Plan) | `internal/allocation/templates/allocation.html` |

- Shared CSS/JS: `web/static/` (embedded by `web/web.go`), copied to
  `public/static/` by the site renderer, so site must render first.
- Nav bar: `{{define "nav"}}` in `web/templates/layout.html:13` for the
  site pages, and a hand copy in each other template (e.g.
  `internal/paper/templates/paper.html:91`).
- Rendering without the private DB: a demo-data renderer kept in the project files (`tools/demo-site/`), not in this repo.

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** one output file each
- **owned-by:** its package
- **joins:** [radar step](../contracts/radar-step.md) (`renderers`),
  [radar.db](../storage/radar-db.md), [state.db](../storage/state-db.md)
- **looks-like-but-is-not:** a company page. Details link out to Goodinfo/Yahoo.

## If you change this

- **Hits:** adding or renaming a page means editing the nav in all nine
  templates; a CSS change in `web/static/style.css` reaches every page;
  render tests in each package.
- **Does not hit:** collected data, paper state, alerts.

## Surfaces

| Surface | Role |
|---|---|
| owner | reads on Pages and phone |
| publish.yml, daily.yml | render and deploy |

## See

- Source: [internal/site/site.go](../../../internal/site/site.go)
