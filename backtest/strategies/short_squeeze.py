"""Active strategy (issue #102): heavily shorted stocks breaking out.

When many shares are sold short (融券) and the price breaks to a new high,
short sellers are losing money and must buy back, which can push the price up
further. The rule, checked after every close:

- A liquid common stock (at least `min_adv_ntd` average traded value, a close
  of at least `min_price`) qualifies when its short-to-margin ratio (券資比:
  short balance / margin balance, both in lots, from that day's 融資融券 report)
  is at least `min_short_ratio`, with at least `min_short_lots` lots short,
  and its close is above the highest close of the previous `breakout_days`
  trading days.
- Buy the qualifiers with the highest ratio into free slots, each with
  1/`max_positions` of equity.
- Sell after `hold_days` trading days, or earlier when the close falls
  `trail_stop` below its highest close since buying. A holding that qualifies
  again restarts its clock.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radar_backtest import data  # noqa: E402
from strategies import swing  # noqa: E402
from strategies.swing import Book, Order  # noqa: E402


class ShortSqueeze(swing.Swing):
    name = "short_squeeze"
    DEFAULTS = {
        "max_positions": 10,
        "min_short_ratio": 0.20,   # 券資比: short lots / margin lots
        "min_short_lots": 500,     # at least this many lots sold short
        "breakout_days": 20,       # close above the previous 20 trading days' highest close
        "min_adv_ntd": 30_000_000,
        "adv_days": 20,
        "min_price": 10.0,
        "hold_days": 20,
        "trail_stop": 0.10,
    }

    def __init__(self, params: dict):
        super().__init__(params)
        self._renewed: dict[str, pd.Timestamp] = {}

    def _frames(self, md) -> dict:
        n = int(self.p["breakout_days"])

        def build(m):
            short = data.daily(m, "tw_margin", "short_balance")
            margin = data.daily(m, "tw_margin", "margin_balance")
            px = m.adj_close
            return {
                "short": short,
                "ratio": short / margin.where(margin > 0),
                "prior_high": px.ffill().shift(1).rolling(n, min_periods=n).max(),
            }
        return swing.panel(md, f"short_squeeze:{n}", build)

    def qualifiers(self, view) -> pd.Series:
        """券資比 of today's qualifiers, highest first."""
        p, md, day = self.p, view._d, view.day
        f = self._frames(md)
        liquid = self.liquid(view)
        close = md.close.loc[day, liquid]
        liquid = list(close[close >= p["min_price"]].index)
        ratio = f["ratio"].loc[day, liquid]
        short = f["short"].loc[day, liquid]
        px = md.adj_close.loc[day, liquid]
        ok = (ratio >= p["min_short_ratio"]) & (short >= p["min_short_lots"]) & (px > f["prior_high"].loc[day, liquid])
        return ratio[ok].sort_values(ascending=False, kind="stable")

    def orders(self, view, book: Book) -> list[Order]:
        p = self.p
        out: list[Order] = []
        quals = self.qualifiers(view)
        for t in book:
            if t in quals.index:
                self._renewed[t] = view.day
        self._renewed = {t: d for t, d in self._renewed.items() if t in book}
        today = view._d.adj_close.loc[view.day]
        for t, h in book.items():
            px = today.get(t)
            if px is None or pd.isna(px):
                continue
            start = max(h.opened, self._renewed.get(t, h.opened))
            if px <= self.peak(view, t, h.opened) * (1 - p["trail_stop"]):
                out.append(Order(t, "sell", 0.0, "trail_stop"))
            elif self.held_days(view, start) >= p["hold_days"]:
                out.append(Order(t, "sell", 0.0, "time"))
        free = self.free(book, selling=len(out))
        for t in [t for t in quals.index if t not in book][:max(free, 0)]:
            out.append(Order(t, "buy", self.slot(book), "entry"))
        return out


def make(params: dict, settings) -> ShortSqueeze:
    return ShortSqueeze(params)


if __name__ == "__main__":
    swing.main(make, ShortSqueeze.name)
