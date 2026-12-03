# Roadmap

Updated 2026-10-17, at the end of Sprint 3. Earlier: 2026-10-15, end of Sprint 2; 2026-10-13, end of Sprint 1; 2026-10-11, after the repository audit
(`/mnt/project-files/audit/repo-audit-2026-10.md` in the project). Update this
file at the end of every sprint. The owner's full handoff is not in the repo;
the section numbers below refer to it.

Status words: **done**, **planned** (with the release it belongs to),
**deferred** (with the trigger that brings it back), **cut** (with the reason).

## Now

Release 1 (trustworthy foundation) is done. The data is complete, versioned,
private and point-in-time for listings and revenue, and both strategies have pinned baselines
([revenue momentum](backtest/baselines/revenue_momentum.md),
[cycle bottom](backtest/baselines/cycle_bottom.md)). Sprint 4 is done; the next sprint is not chosen yet.

**Sprint 0 (done 2026-10-11): fix what was broken or could lose data**

- #37 Paper portfolios and alerts no longer act on a partly collected revenue month.
- #38 The release keeps the previous database and 7 daily snapshots (rollback in README).
- #39 TPEx make-up trading Saturdays are fetched (15 days were missing).
- #40 Fills no longer use an open price outside the day's low-high range.
- #41 This file, PRODUCT.md, short CLAUDE.md.

**Sprint 1 (done 2026-10-13): make results reproducible**

- #42 The revenue backfill had stalled on delisted tickers with no data. It's fixed,
  and now only 8 listed stocks lack revenue (from 813).
- #43 Tests (Go, gofmt, backtester) run before every publish and every collect.
- #44 `radar validate` blocks a publish that loses rows, moves a date backwards or
  has impossible prices. Each snapshot records counts, coverage and commit.
  Backtest reports name their snapshot and code.
- #45 Data-health page.
- #46 Paper and alert state live in `state.db`, apart from market data.
- #47 Telegram alerts are queued and sent only after state is saved.
- #48 Paper trades are also written to an append-only ledger, reconciled each run.
- #49, #51 The daily save retries GitHub errors, resumes a half-finished save, and
  never starts from an empty database.
- #50 Revenue momentum baseline with a regression test. Its first snapshot rotated
  off the release, so #52 re-recorded it and the daily cleanup now keeps any
  snapshot a baseline names.

**Sprint 2 (done 2026-10-15): finish the backtest's honesty checks**

- #56 Listing dates for all listed companies (from TWSE and TPEx), so a stock
  enters the universe only once listed. Industry changes are recorded from now on.
- #57 The 60,229 opens outside the day's range were emerging-board (興櫃) days
  before listing, where FinMind's "open" is a reference price. They are stored as
  "no open" and, with listing dates, leave the backtest universe.
- #53 No buy at a limit-up open; a sell at a limit-down open waits. Same rule in
  the backtester and paper portfolios.
- #54 Reports add volatility, Sortino, drawdown length, exposure, excess return,
  tracking error, information ratio, top-5 trade share and a yearly table.
- #55 Cycle bottom does pick later-delisted stocks; a bug kept their slots
  occupied after delisting. Fixed.
- #60 The backtester counted a half-collected newest day as mass delistings. It now
  skips that day, as paper already did.
- #61 Baselines on snapshot 2026-10-14T19:10:02Z (`radar-2026-10-15.db.gz`, pinned):

  | Test period 2020-01 to 2026-10 | CAGR | Max drawdown |
  |---|---|---|
  | Revenue momentum | 43.3% | -32.9% |
  | Cycle bottom | 27.1% | -46.9% |
  | 0050 | 29.0% | -34.0% |

  The limit rule cost revenue momentum about 3 points a year in the design period:
  the buys it blocks are post-revenue limit-up gaps, among its biggest winners.
  Cycle bottom trails 0050 since 2020 with a deeper drop.

**Sprint 3 (done 2026-10-17): close Release 1**

1. Private database: **done 2026-10-17** (#62, #63). The `data` release lives on
   the private `stocks_but_fr-data` repo; the public release is deleted.
2. Stuck sells: **done 2026-10-17** (#58). A sell on a day the stock doesn't
   trade waits for its next open, in paper and in the backtester.
3. Revenue revisions: **done 2026-10-17** (#64). A stored month keeps its first
   figure; a different later figure goes to `tw_revenue_revisions` with the date
   it was first seen.

**Sprint 4 (done 2026-10-17): current data on time, then the DCA test**

1. #24: **done 2026-10-17**. TWSE's latest day comes from its open data file
   (one request, about 1,300 stocks); TPEx already came from its daily files.
   FinMind backfills and covers stocks the file can't extend cleanly.
2. #20: **done 2026-10-17**. The averaging-down strategy follows the limit and
   halt rules. On real data neither version beats 0050: the martingale made 13.6%
   a year from 2020 (0050 29.0%) but ran out of cash on a quarter of days in
   2012–2019 and lost 58% in 2015; the capped version made 4.4%. Details in
   [docs/dca-results.md](docs/dca-results.md).

**Alpha lab (done 2026-10-25, #76)**: tests 30 short-term signals weekly in the
daily run; the dashboard's Alpha page shows the leaderboard and today's names for
signals that work. First run: only "near the 52-week high" (10–20 day hold)
holds in both periods; revenue news works since 2020 only; 投信 signals faded.
Details in [docs/alpha-lab.md](docs/alpha-lab.md). Next candidates: a paper
portfolio on the 52-week-high signal, and collecting margin/short data (融資融券).

**More Taiwan data (done 2026-11-14, #84, #85, #14)**: three new daily
per-stock tables: margin and short balances (`tw_margin`, 融資融券), P/E, P/B
and dividend yield (`tw_valuations`), and foreign ownership with shares issued
(`tw_foreign_holdings`, so market cap is now known). History backfills from
FinMind over the first dozen or so hourly runs; recent days come from TWSE and
TPEx reports. Every collect step's outcome is logged in `source_runs`, and
`radar health` prints it. Not done: the Health page strip (#90), and
`radar validate` doesn't yet guard the new tables against lost rows.

**US large caps (started 2026-10-31, #2)**: the owner asked to start on US
stocks with the biggest companies. About 50 large caps plus SPY and QQQ get
daily prices (Yahoo chart data, history from 2015) into their own tables and a
US dashboard page. US backtests, paper portfolios, costs and a full SEC
universe are not started.

**Stock ratings (started 2026-11-12, #78)**: the owner asked for short- and
long-term ratings on single Taiwan and US stocks, with a record of how
accurate they are. Every trading day each rated stock gets a 1–5 short-term and
long-term rating, saved with its date and scored when 5, 20, 60 and 120 trading
days have passed; the Ratings page shows hit rates and each stock's record. The
first run also rates about two years of past days as a labelled backtest.
Details in [docs/ratings.md](docs/ratings.md). #79 fixed a date-dependent test
that had stopped every daily run from 2026-11-08 to 11-12.

**Strategy research round 2 (done 2026-11-15, #82, #83, #92)**: the alpha lab
tests 42 signals and reports each one's edge in up and down markets and its share
of positive years. "Near the 52-week high + revenue YoY" is the best signal yet
and only 52-week-high signals pay in up markets ([docs/alpha-lab.md](docs/alpha-lab.md)).
It became an 8th paper portfolio, `near_high`, the first strategy whose backtest
beats 0050 in both periods (17.1% vs 11.9%, 41.7% vs 26.9%). Pullback now buys
only below RSI(2) 5, which cuts its fees by a quarter but still loses since 2020
([docs/active-strategies-results.md](docs/active-strategies-results.md)). Next:
signals from the new margin/short, valuation and foreign-holding data once
their backfill finishes.

**World narratives (started 2026-11-27, #95)**: a 9th paper portfolio,
`narrative`, bets on narratives priced by prediction markets (Fed decisions,
Nvidia's CEO, recession, cross-strait risk). Each run stores Polymarket and
Kalshi odds; cards in `narratives.toml` (and, with an `ANTHROPIC_API_KEY`
secret, a weekly Claude news scan) map each one to the Taiwan stocks that gain
either way. It holds the winners where our view is 8+ points from the odds, or,
without a view, where the odds jumped 10+ points in 5 days. No backtest: odds
history starts now. Page: narratives.html. Next: real views on the starter cards.

**Four data-driven strategies (2026-12-03, #102)**: short squeeze (券資比 +
breakout), foreign holding % climbing, cheap (P/E, P/B) near the 52-week high,
and monthly revenue above its seasonal norm. Only cheap + momentum beats 0050 in
both periods (21.1% vs 11.9%, 26.3% vs 25.7%, with smaller drops); it trades
live as paper portfolio `cheap_momentum`. The other three lose in both
([docs/new-strategies-2026-12.md](docs/new-strategies-2026-12.md)).

Known limits, not scheduled: cycle bottom uses each company's current industry
(past labels aren't available from any source we reach); 14 delisted TWSE names
have no official listing date.

## The handoff, section by section

| § | Section | Status |
|---|---|---|
| 1 | Product charter | done: condensed into PRODUCT.md. **Cut:** Singapore. A third market's calendars, costs and data roughly doubles upkeep for one person; nothing in the strategy research needs it. Bring back if you hold SGX stocks. |
| 2 | Principles | done: in PRODUCT.md |
| 3.1 | Discretionary research | partly done (dashboard, calendar, links out). Rest: see §10–12 |
| 3.2 | Systematic strategies | done for Taiwan (backtester, two strategies, paper) |
| 4.1 | Daily bars, swing horizon | done |
| 4.2 | NT$5M capital, sizing, lots, liquidity, costs | done except: lot sizes (fractional units; fine after 2020-10 odd-lot trading) and slippage (**planned R3**: one cost-stress setting) |
| 4.3 | Benchmarks | done for Taiwan (0050 total return, verified). Other markets **deferred** with them |
| 4.4 | Autonomy progression | done as a rule: research → backtest → paper; live **deferred** (§15) |
| 5 | Reported state | verified in the audit; differences listed there |
| 6 | Six-layer architecture | partly done as boundaries inside the current monolith: state file separate from market data (#46). No new services |
| 7.1 | Curated archive | done for Taiwan prices, events, revenue, flows, listing dates (#56); industry history from 2026-10 on. FX, exchange calendars **deferred** to a second market |
| 7.2 | On-demand data with provenance | **planned R1:** source and retrieval time on stored rows. Filings, transcripts, news **cut**: link out instead |
| 7.3 | Storage technology | SQLite stays. Parquet/DuckDB **deferred** until a backtest load takes over 5 minutes or a second market is added (measured: Parquet loads prices in 3 s instead of 47 s) |
| 7.4 | Storage benchmark | done in the audit |
| 8.1 | Staged publication | **trimmed**, done: snapshots + manifest + validation before publish (#38, #44). A separate candidate store and atomic manifest switching are **cut**: one writer, a daily cadence and kept snapshots cover the same risk |
| 8.2 | Validation checks | done (`radar validate`, #44, #59, #60) |
| 8.3 | Point-in-time | done for revenue (deadline rule), prices, flows. Revenue revisions kept (#64); real filing dates **deferred** until the deadline rule is shown to cost return |
| 8.4 | Reproducibility | done: snapshot id and code version on every backtest run, pinned baselines kept on the release (#44, #50, #52, #61) |
| 8.5 | Data-health dashboard | done: one static page (#45) |
| 9 | Security master | done for Taiwan: listing dates and industry changes (#56). Internal ids, multi-currency, settlement and short rules **deferred** to a second market |
| 10.1 | Market overview | **planned R2:** breadth, new highs and lows, sector strength, from data already stored |
| 10.2 | Sector analysis | **planned R2:** sector revenue and price trends on the dashboard |
| 10.3 | Cross-market comparison | **cut:** needs two markets and normalisation work for little decision value |
| 11.1 | Screening engine | partly done (two rankings). Configurable filters **planned R2** |
| 11.2 | Explainable signals | partly done (alerts say why). **Planned R2** on the dashboard |
| 11.3 | Emerging-trend detection | **planned R3** as hypotheses run through the backtester, not a separate engine |
| 11.4 | Signal history, no duplicate alerts | done: alert outbox is the history, sent only after saving (#47) |
| 12 | Company research pages, thesis records | **cut** as built pages: Goodinfo, Yahoo and MOPS links already cover it. Thesis notes **deferred** until you keep them: a markdown file in the repo is enough to start |
| 13.1 | Versioned strategy definitions | partly done (rules in code, settings in `radar.toml`). **Planned R3:** a version number recorded per run |
| 13.2 | Backtest correctness audit | done (audit). Fixes: #40, #55, #60 done |
| 13.3 | Execution assumptions | done: next open, costs, ADV cap. Price-limit fills done (#53). Partial fills and spread models **cut**: at NT$5M with a 5% ADV cap they change little |
| 13.4 | Robustness (walk-forward, sensitivity, subperiods) | **planned R3** as small scripts |
| 13.5 | Experiment registry | **planned R3**, light: one row and one report per run, with dataset version and a conclusion field. No separate app |
| 13.6 | Metrics | done (#54) |
| 14.1–14.3 | Paper portfolios | done for two strategies, with an append-only ledger in its own file (#46, #48) |
| 14.4 | Portfolio analysis | partly done (equity vs 0050). Attribution **planned R3** |
| 15 | Broker integration, live execution | **deferred**: trigger is a strategy that has paper-traded for 6+ months within its backtest range, and your explicit go-ahead |
| 16 | AI integration | **cut** as a product feature: Claude in this project already summarises and drafts. Numbers stay in code |
| 17.1 | Keep Actions and Pages | done |
| 17.2 | Agent workflow (branches, PRs) | decided 2026-10-15: main-only, per AGENTS.md |
| 17.3 | CI/CD checks | done: tests before every publish and collect (#43) |
| 17.4 | Cost management | done as a rule (PRODUCT.md non-goals). Data release: private since 2026-10-17 (#62, #63) |
| 18 R1 | Trustworthy foundation | done 2026-10-17 (Sprints 0–3) |
| 18 R2 | Market and company intelligence | **planned**, trimmed as above (§10–12) |
| 18 R3 | Research laboratory | **planned**, light (§13) |
| 18 R4 | Multi-market | **deferred**: start a US prices-only universe (≤ 500 names) once R1–R3 work for Taiwan and you want a US sleeve. Singapore cut |
| 18 R5 | Portfolio and execution | ledger done (#48); broker work **deferred** (§15) |
| 19 | Explicitly deferred list | agreed, unchanged |
| 20.1 | Data pipeline tests | done: parsers, backfill resume, validation (#44); rollback steps checked against a stubbed release (#46, #49) |
| 20.2 | Backtest tests | done for engine and strategies on fixtures, plus the baseline regression run (#50) |
| 20.3 | Paper trading tests | done: every paper test reconciles the ledger (#48) |
| 20.4 | Regression testing | done for both strategies (#50, #61) |
| 21 | Documentation | PRODUCT.md, ROADMAP.md, README, AGENTS.md, backtest/README.md. ARCHITECTURE, DATA and RESEARCH files **cut** for now: README and backtest/README cover them at this size. Revisit when either passes about 200 lines |
| 22–23 | Audit | done |
| 24 | Guiding principle | adopted |
