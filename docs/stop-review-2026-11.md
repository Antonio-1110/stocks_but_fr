# Stop review after November 2026 (#99)

The November paper review (#98) had seven of the eight trading portfolios 9–19
points behind 0050. All of them lost the same way. 0050 fell about 20% from Oct 30
to Nov 20 and won back about 15% by Nov 30. Stop losses and trailing stops
sold most holdings at or near the Nov 17–20 low: 112 sells in
November, nearly all stops and only 15 of them winners. The portfolios then sat largely in cash
through the rebound. Fees were small, under 1.3% of capital even for pullback.

So each stop was backtested against a wider one and against none. The runs
used the backtester, the database as of 2026-12-02 and costs. "None" means
0.99, because 0 sells on any loss.

| Strategy | Setting | Design 2012–2019 CAGR / worst drop | Test 2020– CAGR / worst drop |
|---|---|--:|--:|
| revenue_momentum | stop 0.15 (live) | 28.9% / −23.9% | 40.3% / −36.6% |
| | 0.25 | 28.4% / −26.2% | 41.7% / −39.2% |
| | none | 28.4% / −26.2% | 48.2% / −35.4% |
| cycle_bottom | stop 0.25 (was live) | 14.6% / −38.7% | 26.2% / −45.2% |
| | 0.35 | 15.8% / −31.2% | 31.3% / −49.0% |
| | **none (now live)** | **18.2% / −33.5%** | **32.6% / −45.3%** |
| record_revenue | trail 0.10 (live) | 5.5% / −25.7% | 25.2% / −41.1% |
| | 0.15 | 1.7% / −33.5% | 39.2% / −48.0% |
| | 0.20 | 0.7% / −40.8% | 35.3% / −50.3% |
| breakout | ATR × 3 (live) | 0.6% / −46.0% | 5.4% / −48.4% |
| | × 4 | −1.6% / −42.6% | 13.5% / −47.0% |
| | × 5 | 0.7% / −49.4% | 6.2% / −42.5% |
| pullback | stop 0.10 (was live) | 16.7% / −24.0% | −7.3% / −58.7% |
| | 0.15 | 19.7% / −27.7% | −7.8% / −56.7% |
| | **none (now live)** | **20.9% / −24.6%** | **−2.6% / −50.0%** |
| near_high | trail 0.10 (live) | 18.1% / −30.9% | 46.5% / −35.4% |
| | 0.15 | 21.6% / −26.4% | 46.4% / −37.6% |
| | 0.20 | 20.6% / −24.7% | 43.0% / −40.1% |

0050 over the same periods: 12.0% and 25.7%.

## Decisions

A change goes live only if it beats the current setting in both periods.

- **cycle_bottom: no stop.** Better in both periods (+3.6 and +6.4 points)
  with a smaller design drop and the same test drop. Its exit is the revenue
  rollover.
- **pullback: no stop.** Better in both periods, with smaller drops. It still
  holds at most 10 days. It still loses to fees since 2020 whatever the stop.
- revenue_momentum: no stop gains 8 points since 2020 but loses 0.5 in the
  design period, so the 15% stop stays. revenue_momentum_foreign shares that stop.
- near_high: 15% gains 3.5 points in the design period but is 0.1 lower since
  2020, so the 10% stop stays. It's the closest call; look again after more live months.
- record_revenue: wider stops win since 2020 and lose the design period.
- breakout: × 5 is ahead by 0.1 points in the design period, which is
  noise, with a deeper design drop. It stays at × 3. With any stop it is far behind 0050.

The cycle_bottom baseline (`backtest/baselines/cycle_bottom.json`) still
records the 0.25 stop; it needs re-recording before the baseline test is run.
