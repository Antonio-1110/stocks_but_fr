# Objects: the nouns

One card per durable thing an editor asks about. Clusters follow how you
ask, not the folder layout. Each cluster has a generated `_index.md`.

| Cluster | Holds | Index |
|---|---|---|
| storage | the two SQLite files and the private release that keeps them | [storage/_index.md](storage/_index.md) |
| contracts | what two sides agree on: core tables, radar.toml, the step list | [contracts/_index.md](contracts/_index.md) |
| strategies | strategy, the shared Go ranking, paper portfolios, baselines | [strategies/_index.md](strategies/_index.md) |
| dashboard | pages and Telegram alerts the owner sees | [dashboard/_index.md](dashboard/_index.md) |

Not carded yet (open the package directly; add a card when you first need
one): each collector under `internal/market/`, ratings, narratives, alpha
lab, allocation, calendar, health/validate. New cards copy
[../_templates/object.md](../_templates/object.md).
