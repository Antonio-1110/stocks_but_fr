"""Active strategy (issue #102): stocks whose foreign ownership keeps rising.

Foreign investors build positions over weeks, and the exchange publishes each
stock's foreign holding % (外資持股比率) every day. The rule:

- Every `rebalance_days` trading days, look at each liquid common stock's
  foreign holding % now and 5, 10, ... `weeks` x 5 trading days ago. It
  qualifies when the % rose in every one of those `weeks` weekly steps (by
  more than `min_step` points each), and is ranked by the total rise in
  percentage points.
- Hold the top `max_positions`, each bought with 1/`max_positions` of equity.
  A holding is kept while it still qualifies and ranks in the top `exit_rank`.
- Between rebalances, sell a holding whose close falls `stop_loss` below its
  highest close since it was bought.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radar_backtest import data  # noqa: E402
from strategies import swing  # noqa: E402
from strategies.swing import Book, Order  # noqa: E402


class ForeignClimb(swing.Swing):
    name = "foreign_climb"
    DEFAULTS = {
        "max_positions": 10,
        "exit_rank": 30,
        "rebalance_days": 5,
        "weeks": 4,                # foreign % up in each of the last 4 weeks
        "min_step": 0.0,           # percentage points a week, more than this
        "min_adv_ntd": 30_000_000,
        "adv_days": 20,
        "min_price": 10.0,
        "stop_loss": 0.10,
    }

    def __init__(self, params: dict):
        super().__init__(params)
        self._since_rebalance: int | None = None

    def _frames(self, md) -> dict:
        w = int(self.p["weeks"])

        def build(m):
            fp = data.daily(m, "tw_foreign_holdings", "foreign_pct").ffill(limit=5)
            steps = [fp.shift(5 * k) - fp.shift(5 * (k + 1)) for k in range(w)]
            low = steps[0]
            for s in steps[1:]:
                low = np.minimum(low, s)  # NaN in any step stays NaN
            return {"rise": fp - fp.shift(5 * w), "min_step": low}
        return swing.panel(md, f"foreign_climb:{w}", build)

    def ranking(self, view) -> pd.Series:
        p, md, day = self.p, view._d, view.day
        f = self._frames(md)
        liquid = self.liquid(view)
        close = md.close.loc[day, liquid]
        liquid = list(close[close >= p["min_price"]].index)
        rise = f["rise"].loc[day, liquid]
        ok = f["min_step"].loc[day, liquid] > p["min_step"]
        return rise[ok].dropna().sort_values(ascending=False, kind="stable")

    def orders(self, view, book: Book) -> list[Order]:
        p, md, day = self.p, view._d, view.day
        out: list[Order] = []
        selling: set[str] = set()
        today = md.adj_close.loc[day]
        for t, h in book.items():
            px = today.get(t)
            if px is None or pd.isna(px):
                continue
            if px <= self.peak(view, t, h.opened) * (1 - p["stop_loss"]):
                out.append(Order(t, "sell", 0.0, "trail_stop"))
                selling.add(t)
        self._since_rebalance = 0 if self._since_rebalance is None else self._since_rebalance + 1
        if self._since_rebalance % int(p["rebalance_days"]):
            return out
        ranked = list(self.ranking(view).index)
        keep = set(ranked[:int(p["exit_rank"])])
        for t in book:
            if t not in selling and t not in keep:
                out.append(Order(t, "sell", 0.0, "rank"))
                selling.add(t)
        free = self.free(book, selling=len(selling))
        if free <= 0:
            return out
        for t in [t for t in ranked[:int(p["max_positions"])] if t not in book][:free]:
            out.append(Order(t, "buy", self.slot(book), "entry"))
        return out


def make(params: dict, settings) -> ForeignClimb:
    return ForeignClimb(params)


if __name__ == "__main__":
    swing.main(make, ForeignClimb.name)
