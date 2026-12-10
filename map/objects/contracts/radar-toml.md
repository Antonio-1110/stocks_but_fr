---
type: object
cluster: contracts
universe: live
status: verified
entity: radar.toml
description: The single config file for costs, limits, strategies, paper, alerts, pages; read by Go and Python
---

# Config (radar.toml)

`radar.toml` at the repo root. Every cost and strategy parameter lives here
and nowhere else; Go loads it in `internal/config/config.go:292`, Python in
`backtest/radar_backtest/config.py`.

## Why this shape

One place to check assumptions (PRODUCT.md decisions). The backtest and the
live paper portfolio must trade with the same fees, tax and limits, so both
languages read the same file instead of each keeping constants.

## Shape

- Sections (line numbers in radar.toml): `[run]` 5, `[costs.tw]` 10,
  `[backtest]` 18, `[limits.tw]` 28, `[revenue]` 36, `[site.unpriced]` 45,
  `[alerts]` 55, `[paper]` 65, `[strategy.*]` 82-305, `[narratives]` 306,
  `[alpha]` 337, `[us]` 346, `[ratings]` 359, `[allocation]` 381.
- `[paper] strategies` (radar.toml:70) is the list of live paper portfolios.
- `[alerts] rules` (radar.toml:61) is the list of live Telegram rules.
- Go struct: `internal/config/config.go:12`; defaults at `:312`.
- `narratives.toml` is a second, hand-edited file for narrative cards (#95).

Verified 2026-12-10 at `b1fb8ae`.

## Connected to

- **owns:** every tunable number
- **owned-by:** the owner; AGENTS.md lets an issue add its own section only
- **joins:** [strategy](../strategies/strategy.md) (`[strategy.<name>]`),
  [paper portfolio](../strategies/paper-portfolio.md) (`[paper]`),
  [alerts](../dashboard/alerts.md) (`[alerts]`)
- **looks-like-but-is-not:** a place for secrets. Keys come from env vars (README).

## If you change this

- **Hits:** Go config struct and its test (`internal/config/config_test.go`),
  Python `config.py`, every backtest result (rerun or re-pin
  [baselines](../strategies/baseline.md)), live paper portfolios from the
  next run. Removing a name from `[paper] strategies` stops that portfolio.
- **Does not hit:** stored data in radar.db; past paper fills (they are recorded).

## Surfaces

| Surface | Role |
|---|---|
| every `radar` command, backtester, alpha lab | read |
| owner and agents | edit |

## See

- Source: [radar.toml](../../../radar.toml)
