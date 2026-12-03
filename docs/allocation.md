# Asset allocation and monthly income (issue #103)

What it is: three fixed mixes ("stages") of Taiwan-listed ETFs in `radar.toml`
`[allocation]`, a page (`allocation.html`, "Plan" in the nav) and a paper
portfolio (`allocation`, the build stage, 5M NTD). Nothing personal is stored in
the repo or on the page: the page's calculator runs in the viewer's browser.

| Stage | Growth (0050, 00646) | High dividend (0056, 00878, 00919) | Bonds (00937B) | When |
|---|---|---|---|---|
| build | 70% | 20% | 10% | now, while the goal is far |
| bridge | 50% | 35% | 15% | portfolio ≥ `bridge_at` (50%) of the goal |
| income | 30% | 50% | 20% | at the goal: live on payouts |

The three high-dividend funds pay in different months (0056 Jan/Apr/Jul/Oct,
00878 Feb/May/Aug/Nov, 00919 Mar/Jun/Sep/Dec) and 00937B pays monthly, so every
calendar month has cash. Income funds are Taiwan-listed on purpose: US dividends
to Taiwan residents lose 30% to US withholding.

## Backtest (2026-12-03 database)

`cd backtest && python -m radar_backtest.allocation [--start YYYY-MM-DD]`. Per
1M NTD, with `[costs.tw]` fees, rebalanced at quarter starts when a fund drifts
5 points. Before a fund listed, a proxy with the same payout style stands in:
00919←00713, 00937B←00720B, 00878←0056 (so before 2023 some months have no cash).

### Funds

| Fund | Bucket | Listed | Planning yield | Last 12 months | Pays in |
|---|---|---|---|---|---|
| 0050 | growth | 2010-01-04 | 2.8% | 2.0% | 1, 7 |
| 0056 | income | 2010-01-04 | 9.0% | 10.3% | 1, 4, 7, 10 |
| 00646 | growth | 2015-12-14 | 0.0% | 0.0% | none |
| 00878 | income | 2020-07-20 | 8.2% | 11.0% | 2, 5, 8, 11 |
| 00919 | income | 2022-10-20 | 9.6% | 12.3% | 3, 6, 9, 12 |
| 00937B | bonds | 2023-12-05 | 5.6% | 5.7% | 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12 |

### Stages

| Stage | CAGR (reinvested) | Worst drop | Volatility | Cash paid / year on 1M (payout mode, by year) | Months with cash | Smallest month |
|---|---|---|---|---|---|---|
| build | 18.5% | -26.9% | 16.8% | 2019 3.5%, 2020 3.5%, 2021 4.4%, 2022 5.0%, 2023 5.4%, 2024 6.6%, 2025 7.4% | 73% | 0 |
| bridge | 17.2% | -26.2% | 15.0% | 2019 4.1%, 2020 3.6%, 2021 5.2%, 2022 5.5%, 2023 6.4%, 2024 9.0%, 2025 9.2% | 73% | 0 |
| income | 15.6% | -25.5% | 13.8% | 2019 4.7%, 2020 3.8%, 2021 5.8%, 2022 6.1%, 2023 7.4%, 2024 10.7%, 2025 10.6% | 73% | 0 |
| 0050 only | 23.3% | -34.0% | 22.3% | | | |

Period: 2018-03-01 to 2026-12-03.


### Since 2024 (all real funds, no proxies)

| Stage | CAGR (reinvested) | Worst drop | Volatility | Cash paid / year on 1M (payout mode, by year) | Months with cash | Smallest month |
|---|---|---|---|---|---|---|
| build | 32.9% | -21.9% | 20.8% | 2025 4.6% | 100% | 1,798 |
| bridge | 28.2% | -20.6% | 19.0% | 2025 5.9% | 100% | 2,975 |
| income | 23.9% | -20.2% | 17.5% | 2025 7.3% | 100% | 4,152 |
| 0050 only | 48.2% | -27.5% | 28.9% | | | |

Period: 2024-01-02 to 2026-12-03.

## What it says

- 0050 alone returned more (23.3% a year since 2018 vs 18.5% for build), in a
  period dominated by TSMC. The mixes cut the worst drop from −34% to about −26%
  and volatility by a quarter to a third.
- Payouts grow with the portfolio: the income stage's cash rose from ~4-5% of
  the starting money a year to ~10% by 2024-25, because the funds themselves rose.
- Taking 4% a year from 0050 by selling shares paid about the same total cash
  since 2018 (640k vs 669k per 1M for the income stage's payouts) and left almost
  twice the money behind (4.4M vs 2.3M). Dividends are a way to receive cash,
  not extra return; the stages buy smoother monthly cash and smaller drops.
- Recent high-dividend payouts (10-12% trailing) include distributed capital
  gains from the 2025-26 rally. The page plans on the 5-year average instead.

Next: once the paper portfolio has a few months, compare it with 0050 on the
Paper page like the others.
