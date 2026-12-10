---
type: object
cluster: dashboard
universe: live
status: verified
entity: internal/alerts/alerts.go
description: Telegram alert rules, their memory of who is on each list, and the outbox
---

# Telegram alerts

Rules in `[alerts] rules` (`radar.toml:61`): `revenue_momentum` and
`unpriced`. A stock that enters a rule's top list is queued as a Telegram
message; it can alert again only after falling below the exit rank, and its exit
is reported in the rule's message (#105).

## Why this shape

Messages are queued during collect and sent only after state.db is saved
(#47), so a failed save can never send the same alert twice. Undelivered
messages older than 72 hours expire instead of arriving late.

## Shape

- Tables in state.db: `alert_state (rule, ticker, since)`, `alert_rules`,
  `alert_outbox` (append-only; only `sent_at`/`sent_via` are set, once)
  (`internal/alerts/alerts.go:33`).
- Rule type and list: `internal/alerts/alerts.go:70`, `ruleFor` at `:111`.
- Queue: `Run` at `internal/alerts/alerts.go:83`; send: `Notify` at
  `internal/alerts/notify.go:22`; Telegram client in `telegram.go`.
- Env: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`; without them, notify logs instead.
- Exit messages (a stock leaving a list) added in #105.

Verified 2026-12-10 at `484a808`.

## Connected to

- **owns:** alert_* tables
- **owned-by:** `internal/alerts/`
- **joins:** [revenue momentum ranking](../strategies/revenue-momentum-ranking.md)
  (same package), `site.LoadTW` for `unpriced`, [state.db](../storage/state-db.md)
- **looks-like-but-is-not:** the run-failure Telegram messages, which come
  from `.github/workflows/watch.yml`, not this package.

## If you change this

- **Hits:** the order of daily.yml's save and send steps; paper portfolios
  if the change touches `momentum.go` or `coverage.go`.
- **Does not hit:** the dashboard pages; watch.yml.

## Surfaces

| Surface | Role |
|---|---|
| `radar collect` (alerts step) | queues |
| `radar notify` | sends and marks |
| owner | reads Telegram |

## See

- Source: [internal/alerts/alerts.go](../../../internal/alerts/alerts.go)
