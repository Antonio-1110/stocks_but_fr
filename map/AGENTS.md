# Map of stocks_but_fr

An edit graph of this repo: what the durable things are, how they move each
day, and what else moves if you change one. The code is the source of truth;
cards cite it and never replace it. Verified against commit `b1fb8ae`
(2026-12-10).

## Names that collide

| You will hear | It means |
|---|---|
| "the database", radar.db | market data: `data/radar.db`, saved as `radar.db.gz` on the private data release |
| state, state.db | paper portfolios, alerts, ratings: `data/state.db`, attached to every connection as schema `state` |
| a strategy | up to three separate things: a Python file in `backtest/strategies/`, a `[strategy.<name>]` section in `radar.toml`, and a Go `decide` in `internal/paper/` |
| revenue momentum ranking | `internal/alerts/momentum.go`, shared by the Telegram alerts and two paper portfolios; the backtest has its own copy in Python |
| the site, the dashboard | static pages rendered into `public/` by `radar render`, deployed to GitHub Pages |
| a snapshot | one validated copy of radar.db (row in `snapshots`, `radar-YYYY-MM-DD.db.gz` on the release) |
| the daily run | `.github/workflows/daily.yml`, which actually runs hourly |

## Where to go

| If you are | Open |
|---|---|
| new here | [CONTEXT.md](CONTEXT.md): how to walk this map, and what is live, leftover or ghost |
| about to change something | [effects/CONTEXT.md](effects/CONTEXT.md): which cards to open first |
| asking what a thing is | [objects/CONTEXT.md](objects/CONTEXT.md), then one cluster's `_index.md` |
| asking how a run works | [processes/CONTEXT.md](processes/CONTEXT.md) |
| adding a card | copy from [_templates/](_templates/), node types in [_meta/schema.md](_meta/schema.md) |

The repo's working rules (main only, claim an issue, stay in your files) are
in [../AGENTS.md](../AGENTS.md). This map adds no rules.
