"""Active strategy (issue #102): monthly revenue well above its seasonal norm.

Taiwan companies report revenue every month, and most businesses are seasonal,
so a month is judged against what it usually is. The expected revenue for a
month is the same month last year, scaled by how much the company has grown
over the past year: last year's month x (revenue over the 12 months before
this one) / (revenue over the 12 months before those). The surprise is the
month's revenue over that expectation, minus one. The rule:

- On the first trading day after this month's revenue deadline (the 10th, or
  the next trading day), a liquid common stock qualifies when last month's
  surprise is at least `min_surprise`, its YoY is at least `min_yoy_pct`, and
  last year's same month was at least `min_base_ntd`.
- Buy the biggest surprises into free slots, each with 1/`max_positions` of
  equity. A holding that surprises again restarts its clock. Otherwise it is
  sold after `hold_days` trading days, or earlier on a `trail_stop` trailing
  stop. (The order logic is record_revenue's, #70.)
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from strategies import record_revenue, swing  # noqa: E402


def surprise(wide: pd.DataFrame) -> pd.DataFrame:
    """Month x ticker revenue -> revenue / seasonal expectation - 1."""
    wide = wide.asfreq("MS")
    last12 = wide.shift(1).rolling(12, min_periods=12).sum()      # months m-12..m-1
    prior12 = wide.shift(13).rolling(12, min_periods=12).sum()    # months m-24..m-13
    expected = wide.shift(12) * last12 / prior12.where(prior12 > 0)
    return wide / expected.where(expected > 0) - 1


class RevenueSurprise(record_revenue.RecordRevenue):
    name = "revenue_surprise"
    DEFAULTS = {
        "max_positions": 10,
        "min_surprise": 0.30,        # revenue at least 30% above its seasonal expectation
        "min_yoy_pct": 20.0,
        "min_base_ntd": 10_000_000,
        "min_adv_ntd": 20_000_000,
        "adv_days": 20,
        "hold_days": 20,
        "trail_stop": 0.10,
        "revenue_deadline_day": 10,
    }

    def records(self, view) -> pd.DataFrame:
        """Last month's qualifiers, biggest surprise first."""
        p, md = self.p, view._d
        sur = swing.panel(md, "revenue_surprise", lambda m: surprise(m.revenue.pivot_table(
            index="month", columns="ticker", values="revenue", aggfunc="last").sort_index()))
        newest = (view.day.to_period("M") - 1).to_timestamp()
        empty = pd.DataFrame(columns=["surprise"])
        if newest not in sur.index:
            return empty
        rev = view.revenue()
        last = rev[rev["month"] == newest].set_index("ticker")
        cands = [t for t in self.liquid(view) if t in last.index]
        if not cands:
            return empty
        s = sur.loc[newest, cands]
        yoy = last.loc[cands, "yoy_pct"]
        base = last.loc[cands, "revenue"] / (1 + yoy / 100)
        ok = (s >= p["min_surprise"]) & (yoy >= p["min_yoy_pct"]) & (base >= p["min_base_ntd"])
        out = pd.DataFrame({"surprise": s[ok]}).rename_axis("ticker").reset_index()
        out = out.sort_values(["surprise", "ticker"], ascending=[False, True])
        return out.set_index("ticker")


def make(params: dict, settings) -> RevenueSurprise:
    return RevenueSurprise(params)


if __name__ == "__main__":
    swing.main(make, RevenueSurprise.name)
