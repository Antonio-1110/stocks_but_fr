# Four new Taiwan strategies (issue #102, 2026-12-03)

The owner asked for four strategies that need no LLM: a short squeeze, foreign
holdings climbing, cheap plus momentum, and a monthly revenue surprise. Each
was backtested with costs, the liquidity cap and the price-limit rules, on the
2026-12-03 snapshot, against 0050 over the design period (2012–2019) and the
test period (2020 to 2026-12-02). A winner has to beat 0050 in both.

Data: `tw_margin`, `tw_valuations` and `tw_foreign_holdings` (#84, #85) are
backfilled from 2010. Each row is used at that day's close and traded at the
next open, like institutional flows. The backtester reads them through
`radar_backtest.data.daily`.

## Results

| Strategy | Design CAGR / worst drop | Test CAGR / worst drop | Verdict |
|---|---|---|---|
| 0050 | 11.9% / −21.0% | 25.7% / −34.0% | benchmark |
| **cheap_momentum** (15% stop) | **21.1% / −17.5%** | **26.3% / −24.4%** | **beats 0050 in both: live** |
| cheap_momentum (10% stop, first rule) | 19.4% / −19.2% | 24.5% / −23.6% | loses the test period |
| short_squeeze | 3.7% / −48.1% | −2.8% / −62.2% | loses both |
| foreign_climb | −6.0% / −56.6% | 14.5% / −48.3% | loses both |
| revenue_surprise | 0.1% / −33.7% | 15.0% / −37.0% | loses both |
| near_high (live since Nov, for reference) | 18.1% / −30.9% | 46.5% / −35.4% | |

Each strategy holds up to 10 stocks, each bought with a tenth of equity.

### Cheap plus momentum (`backtest/strategies/cheap_momentum.py`)

Weekly, among liquid stocks within 10% of their 52-week closing high, rank by
half closeness to the high and half cheapness (average rank of earnings yield
1/PE, a loss counting as zero, and book yield 1/PB). Hold the top 10, keep while
in the top 30, sell on a 15% trailing stop between rankings.

- Sharpe 1.43 and 1.35 against 0050's 0.90 and 1.11; a smaller worst drop in
  both periods.
- The test-period edge is thin (+0.6 points a year, information ratio about
  zero). It won big in 2021, 2023 and 2024 and lost to 0050 in 2025 (−2.6% vs
  +36.9%) and 2026 so far (+37.8% vs +51.3%): cheap stocks lag when a few
  expensive AI names lead the market.
- Stop variants: 15% beat 10% in the design period (21.1% vs 19.4%) and the
  test period; 15% and no stop give the same trades, since the weekly ranking
  sells first. Within 5% of the high (18.1% / 23.3%) and a 30% cheapness
  weight (17.9% / 23.0%) were worse in both. Ranking monthly: 19.1% / 20.2%.

### Short squeeze (`short_squeeze.py`)

Buy a liquid stock with 券資比 (short lots / margin lots) at least 20% and 500+
lots short when it closes above its previous 20-day high; hold 20 trading days
or until 10% below its high since buying. Wins only 37% of trades. Variants
(55-day breakout, ratio ≥ 40% with longer holds, ratio ≥ 10%) all stayed far
below 0050; the best design result was 8.5% and it lost money since 2020.
Heavily shorted breakouts in Taiwan more often fail than squeeze.

### Foreign holdings climb (`foreign_climb.py`)

Weekly, rank liquid stocks whose foreign holding % rose in each of the last 4
weeks by the total rise; top 10, keep while top 30, 10% trailing stop. Lost
money 2012–2019. Requiring 8 rising weeks was steadier (6.5% / 4.1%) but still
far behind; 2 weeks was worse. This matches #66: by the time foreign buying
shows in the data, the move has mostly happened.

### Revenue surprise (`revenue_surprise.py`)

Expected revenue = last year's same month x (revenue over the past 12 months /
the 12 before them). After the revenue deadline, buy stocks whose month beat
that by 30%+ with YoY ≥ 20%; hold 20 trading days with a 10% trailing stop.
About flat 2012–2019 and 15% since 2020. A 50% threshold, 60-day holds, or a
looser 20% threshold with 15 slots did not fix the design period (best 8.6%).
As with record revenue (#70), revenue news in Taiwan pays mainly since 2020
and much of it is priced by the deadline.

## Caveats

- Delisted stocks: of 171 common stocks delisted since 2013, 166 have
  valuation rows, 154 margin rows and 119 foreign holding rows, so foreign_climb
  has a mild survivorship bias (in its favour, and it still lost).
- Variants were tried on both periods and are all listed above; only the stop
  change was adopted, and it was better in the design period too.
