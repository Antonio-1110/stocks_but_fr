# How to walk this map

The map is a System map (Interpretable Context Methodology): a shelf of
**object cards** (nouns), a shelf of **process cards** (verbs), and a
**change-impact index**. It never moves or restates code. A card names the
owning file and line, says why the thing has its shape, and lists what a
change to it hits first.

## Reading order

1. [AGENTS.md](AGENTS.md) for names and routing.
2. [effects/CONTEXT.md](effects/CONTEXT.md) if you are changing something.
3. One cluster `_index.md`, then only the cards it points you at.

Do not read every card. Each one stands alone with its citations.

## Universes

| Universe | Meaning here |
|---|---|
| **live** | Runs in the daily or publish workflow today. Cite and build against these. |
| **leftover** | Still in the tree, not on the main path: `breakout` and `pullback` (in `internal/paper/paper.go` `strategyFor`, retired from `[paper] strategies` in #101), backtest-only research strategies (`dca`, `foreign_flow` variants, `swing`, `short_squeeze`, `foreign_climb`, `revenue_surprise`), and the results notes in `docs/`. |
| **ghost** | Named but not built: `internal/companies/`, `internal/sources/`, `internal/themes/`, `internal/exposure/` in the root AGENTS.md layout. Do not build against them. |

The root AGENTS.md layout tree predates US coverage, ratings, alpha,
narratives, allocation, health and validate. The cards here list what exists.

## Keeping it true

- A card is `status: verified` only with a date, a commit and citations.
  When you change code a card cites, update the card's line numbers in the
  same commit, or set it to `stale`.
- After adding or editing cards, regenerate the indexes and check links,
  from `map/`:
  `python3 -I _tools/index.py objects/storage objects/contracts objects/strategies objects/dashboard processes`
  `python3 -I _tools/links.py`
- Indexes (`_index.md`) are generated. Never edit them by hand.
