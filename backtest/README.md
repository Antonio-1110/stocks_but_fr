# Backtester

Python engine that every strategy plugs into. It reads only `data/radar.db`
(written by `radar collect`) and `radar.toml`.

```sh
cd backtest
python3 -m pip install -e '.[dev]'
python3 -m pytest                       # fixture data only, no network
python3 -m radar_backtest buy_and_hold  # 0050 buy and hold, the sanity check
python3 -m radar_backtest revenue_momentum   # a file in strategies/
```

Each run covers the design period and the test period from `radar.toml`
(each starting from the initial capital in cash), runs the benchmark through
the same engine, writes a Markdown and an HTML report to `reports/`, and adds
one row per period to the `backtest_runs` table (`--no-save` skips that).

## Laptop suite

`backtest/bt` runs everything on your own machine. Link it onto your PATH if
you like (`ln -s "$PWD/backtest/bt" ~/bin/bt`); it works from any directory.

| Command | What it does |
|---|---|
| `bt setup [--store DIR]` | Creates `.venv` and installs the backtester. `--store` keeps pinned snapshots in `DIR/snapshots` (for example on another disk) and links `data/snapshots` to it. It never replaces a folder that has files in it. Safe to rerun. |
| `bt sync` | Fetches market data into `data/radar.db`. Flags: `--pinned` (the baseline snapshots), `--all`, `--check`, `--force`. |
| `bt run` | Runs the strategies over the design and test periods, then rebuilds the leaderboard. |
| `bt sweep` | Runs a parameter sweep, then rebuilds the leaderboard. |
| `bt results` | Rebuilds `reports/index.html` from `data/lab.db` and prints the table. `--batch`, `--out` and `--open` are passed on. |
| `bt alpha` | Runs the alpha lab to `reports/alpha.md`. It saves nothing to the database, because the online daily run owns those tables. |
| `bt baseline` | Reruns the baselines on their pinned snapshot. Needs `bt sync --pinned` first. |
| `bt backup` | Copies the database and paper state to another disk. See "Backups" below. |
| `bt test` | Runs the unit tests. No network. |
| `bt status` | Shows the data snapshot, last data day, free disk and memory, and the newest batch. Works offline, before setup. |

Typical flow:

```sh
backtest/bt setup
backtest/bt sync          # downloads about 840 MB each time the data changed
backtest/bt run
backtest/bt sweep revenue_momentum --grid top_n=8,12,16 --grid stop_loss=0.10,0.15
backtest/bt results --open
```

Where files live:

- `data/radar.db`: market data. `bt sync` replaces it.
- `data/lab.db`: your results (`backtest_runs` and `lab_jobs`). Never replaced by sync.
- `data/snapshots/`: pinned copies of the data for baselines. Can be a link to another disk.
- `backtest/reports/`: HTML and Markdown reports and the leaderboard page.

`sync` signs in to GitHub with `GH_TOKEN`, the `gh` CLI, or git's saved GitHub login.

The leaderboard sorts by test excess CAGR over 0050, because parameters were
tuned on the design period. A strategy that beats 0050 in design but not in
test is flagged. It warns when the rows come from different data snapshots or
code versions: those numbers are not comparable.

Sweep honesty rule: a sweep is ranked by design Sharpe only. The test columns
are there to check the choice. Picking the setting with the best test result
is overfitting, and the test period is then spent.

This suite never collects data and never uploads any (`bt backup` only checks in). The online daily
run stays the only source of paper portfolios.

### Backups

`bt backup --install --to /mnt/disk/stocks-backup` keeps long-term copies of the
private data release on another disk:

- `state/`: paper portfolios and alert history, once a day (about 7 MB). Nothing can rebuild these.
- `market/`: the whole market database, once a week (about 840 MB).

A systemd user timer looks every hour and copies only what is due, so a day
missed while the machine was off is caught up soon after it is back. Each copy
must match the release's checksum and open as a sound database. No copy is
deleted, and the release itself is only read. If the folder is missing (disk not mounted), nothing is written.

`bt backup` runs it now, `--status` shows what is there, `--verify` rechecks
every copy. To restore, `gunzip -k` a copy; to put it back online, upload it to
the data release as described in the root README, "Daily run".

Alerts go through GitHub, so there is no Telegram token on this machine. Once a
day it checks in by updating `laptop/backup.json` in the data repo, so its
GitHub login needs Contents write there. `.github/workflows/watch.yml` looks
every 6 hours, and opens an issue and sends Telegram when backups keep failing
or nothing was heard for 72 hours, also when the machine is simply off. The
next good check-in closes the issue.

## Writing a strategy

`strategies/<name>.py` defines `make(params, settings)` returning an object with
`name`, `params` and `targets(view)`. `params` is radar.toml's
`[strategy.<name>]` table. The engine calls `targets` after every close with a
point-in-time view (`radar_backtest.data.PointInTime`): prices up to that day,
revenue only after its `announced_on` date, flows up to that day, and the
companies listed that day. Return `{ticker: weight}` (fractions of equity,
summing to at most 1) to rebalance at the next open, or `None` to do nothing.

## Alpha lab (issue #76)

```sh
python3 -m radar_backtest.alpha --report alpha.md      # all signals, about 6 minutes
python3 -m radar_backtest.alpha --only trust_5d --no-save
```

Tests every signal in `radar_backtest/signals.py` (price, volume, 外資/投信/自營
flows, monthly revenue, ex-dividend dates) for 1, 5, 10 and 20-day edge: rank
IC and top-decile (or event) return above the average liquid stock, net of a
round trip of `[costs.tw]`, in the design period, the test period and the last
12 months, plus the same edge acted on a day late. A "passes" verdict needs a
Bonferroni-sized t-stat in 2012–2019 and t >= 2 from 2020. Results go to the
`alpha_results` and `alpha_picks` tables, which the dashboard's Alpha page
shows; the daily run refreshes them once a week. Settings: `[alpha]` in
radar.toml. To add a signal, write a function of `Inputs` and add it to
`SIGNALS`; its direction is fixed before looking at results.

## What the engine assumes

- Fills at the next trading day's open, on dividend/split-adjusted prices, with
  fractional units (Taiwan allows odd lots).
- Commission x broker discount with a minimum fee per order, sell tax (ETF rate
  for `00xx` codes), all from `[costs.tw]`.
- A buy can't make a position larger than `max_adv_fraction` of its
  `adv_days`-day average traded value; the rest stays cash.
- Rebalancing trades under `min_trade_value` are skipped; full exits always happen.
- A held stock whose prices stop is sold at its last traded close. This also
  happens if the collector simply hasn't updated that stock yet, so refresh
  data before trusting the last weeks of a run.
- A stock with no price on the fill day is skipped and counted in the report.
- An open outside the day's low-high range (FinMind has many on TWSE stocks)
  is treated as missing, so that day fills at the close.
- Price limits (`[limits.tw]`, issue #53): ±10% since 2015-06-01, ±7% before.
  A buy whose fill-day open is at limit-up (against the previous close, both
  adjusted, within `tolerance` for tick rounding) is skipped. A sell whose open
  is at limit-down waits for the next open, every day until it fills, unless a
  new signal replaces it first. `RunResult.limit_blocked` counts both (blocked
  buys plus days a sell waited; `limit_blocked_buys` and `limit_deferred_sells`
  are the parts). The paper portfolios apply the same rule.

## Baselines (issues #50, #61)

`baselines/<strategy>.md` is the reference result for each strategy (revenue
momentum, cycle bottom), on a pinned data snapshot. `tests/test_baseline.py` reruns
every baseline and fails on drift
(skipped unless `RADAR_BASELINE_DB` points to the snapshot). A change that moves
the numbers on purpose records a new baseline instead.
The daily run never deletes a dated snapshot named by a baseline's
`snapshot.asset`, so the pinned data stays downloadable.

## Checked against real data (issue #23)

On FinMind data collected 2026-10-09, `buy_and_hold` on 0050 matched 0050's
dividend-adjusted return after costs:

| Period | 0050 adjusted close | Backtest | Gap explained by |
|---|---|---|---|
| 2012-01-02 to 2019-12-31 | +148.94% | +146.52% | first-night gap (49.06 close to 49.50 open, +0.90%) and one buy commission (NTD 4,271) |
| 2020-01-02 to 2026-10-08 | +478.88% | +474.56% | first-night gap (97.65 to 98.30, +0.67%) and one buy commission (NTD 4,271) |

The adjusted closes were rebuilt independently from raw closes, FinMind's
dividend table (it matches Yuanta's published 0050 distributions) and the
2025-06-18 1:4 split, and agree to the last digit except on the split day,
where the exchange's rounded reference price moves the 2020+ figure by 0.03
points. No engine change was needed.
