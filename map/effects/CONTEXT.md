# Effects: what to open before a change

A catalog, not a waterfall. Each row names the cards to read first; the
cards hold the Hits / Does not hit. If a row and a card disagree, fix the card.

## Changing something inside the repo

| If you are changing | Open |
|---|---|
| a core table or `internal/model/` | [shared schema](../objects/contracts/shared-schema.md), [radar.db](../objects/storage/radar-db.md), [baseline](../objects/strategies/baseline.md) |
| a collector, or adding one | [radar step](../objects/contracts/radar-step.md), [radar.db](../objects/storage/radar-db.md) |
| a number in `radar.toml` | [radar.toml](../objects/contracts/radar-toml.md), then the strategy it belongs to |
| a strategy's rules | [strategy](../objects/strategies/strategy.md): change Python and Go together |
| adding a paper portfolio | [strategy](../objects/strategies/strategy.md), [paper portfolio](../objects/strategies/paper-portfolio.md), [paper-step](../processes/paper-step.md) |
| `internal/alerts/momentum.go` or `coverage.go` | [revenue momentum ranking](../objects/strategies/revenue-momentum-ranking.md): four paper portfolios move too |
| alert messages or rules | [alerts](../objects/dashboard/alerts.md) |
| fills, costs, limits, the ledger | [paper portfolio](../objects/strategies/paper-portfolio.md), [backtest-run](../processes/backtest-run.md) |
| a page, the nav, or CSS | [dashboard page](../objects/dashboard/page.md): nav is copied in nine templates |
| the backtest engine | [backtest-run](../processes/backtest-run.md), [baseline](../objects/strategies/baseline.md) |
| a workflow | [daily-run](../processes/daily-run.md), [publish-on-push](../processes/publish-on-push.md), [run-watch](../processes/run-watch.md), [data release](../objects/storage/data-release.md) |
| where state lives | [state.db](../objects/storage/state-db.md), [data release](../objects/storage/data-release.md) |

## What points into the repo from outside

Nothing in the tree names these, so a change can break them silently.

| Outside consumer | Depends on | Card |
|---|---|---|
| private repo `stocks_but_fr-data`, release `data` | asset names `radar.db.gz`, `state.db.gz`, `radar-YYYY-MM-DD.db.gz` | [data release](../objects/storage/data-release.md) |
| Actions secrets and variables: `DATA_TOKEN`, `DATA_REPO`, `FINMIND_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `ANTHROPIC_API_KEY` | env names in the workflows | [daily-run](../processes/daily-run.md) |
| GitHub Pages (deploy from Actions) | `public/` and the `pages` concurrency group | [dashboard page](../objects/dashboard/page.md) |
| GitHub issue labels `in-progress`, `run-failure`, `review` | issue titles `Paper review YYYY-MM` | [run-watch](../processes/run-watch.md), [daily-run](../processes/daily-run.md) |
| the scheduled monthly strategy review (3rd of each month) | `radar review` output and the review issue | [paper portfolio](../objects/strategies/paper-portfolio.md) |
| the owner's Raspberry Pi via `compose.yaml` and `Dockerfile` | `radar collect` / `render` commands, `data/` paths | [radar step](../objects/contracts/radar-step.md) |

Ask the owner before trusting this list as complete.
