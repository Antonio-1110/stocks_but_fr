"""Active strategy (issue #102): cheap stocks near their 52-week high.

Value and momentum each pay on their own and tend to fail at different times;
a stock that is both cheap and at a high has the market starting to notice it.
The rule is near_high's (#92) with cheapness in place of revenue growth:

- Every `rebalance_days` trading days, rank liquid common stocks (a close of
  at least `min_price`) that are within `max_below_high` of their `high_days`
  closing high and have a positive P/B, by the weighted average of the
  percentile ranks of closeness to the high (weight 1 - `cheap_weight`) and
  cheapness (`cheap_weight`). Cheapness is the average rank of earnings yield
  (1 / P/E; a loss, which has no P/E, counts as zero) and book yield (1 / P/B),
  from the exchange's daily valuation report.
- Hold the top `max_positions`, keep a holding while it ranks in the top
  `exit_rank`, and between rankings sell on a `stop_loss` trailing stop.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radar_backtest import data  # noqa: E402
from strategies import near_high, swing  # noqa: E402


class CheapMomentum(near_high.NearHigh):
    name = "cheap_momentum"
    DEFAULTS = {
        "max_positions": 10,
        "exit_rank": 30,
        "rebalance_days": 5,
        "high_days": 250,
        "max_below_high": 0.10,    # within 10% of the 52-week closing high
        "cheap_weight": 0.5,
        "min_adv_ntd": 30_000_000,
        "adv_days": 20,
        "min_price": 10.0,
        "stop_loss": 0.10,
    }

    def _frames(self, md) -> dict:
        n = int(self.p["high_days"])

        def build(m):
            px = m.adj_close.ffill()
            per = data.daily(m, "tw_valuations", "per").ffill(limit=5)
            pbr = data.daily(m, "tw_valuations", "pbr").ffill(limit=5)
            ey = (1 / per.where(per > 0))
            ey = ey.where(ey.notna() | pbr.isna(), 0.0)  # a loss: no P/E, no earnings yield
            return {"close_to_high": m.adj_close / px.rolling(n, min_periods=int(0.8 * n)).max(),
                    "earnings_yield": ey, "book_yield": 1 / pbr.where(pbr > 0)}
        return swing.panel(md, f"cheap_momentum:{n}", build)

    def ranking(self, view) -> pd.Series:
        p, md, day = self.p, view._d, view.day
        liquid = self.liquid(view)
        close = md.close.loc[day, liquid]
        liquid = list(close[close >= p["min_price"]].index)
        f = self._frames(md)
        near = f["close_to_high"].loc[day, liquid]
        by = f["book_yield"].loc[day, liquid]
        ey = f["earnings_yield"].loc[day, liquid]
        ok = (near >= 1 - p["max_below_high"]) & by.notna() & ey.notna()
        near, by, ey = near[ok], by[ok], ey[ok]
        if near.empty:
            return near
        cheap = (ey.rank(pct=True) + by.rank(pct=True)) / 2
        w = float(p["cheap_weight"])
        score = (1 - w) * near.rank(pct=True) + w * cheap.rank(pct=True)
        return score.sort_values(ascending=False, kind="stable")


def make(params: dict, settings) -> CheapMomentum:
    return CheapMomentum(params)


if __name__ == "__main__":
    swing.main(make, CheapMomentum.name)
