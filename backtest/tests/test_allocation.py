import pandas as pd
import pytest

from radar_backtest.allocation import series_from_frames, simulate, spliced, income_stats, etf_table
from radar_backtest.config import Costs

FREE = Costs(commission_rate=0, broker_discount=1, min_commission=0, sell_tax=0, etf_sell_tax=0)


def frames():
    days = pd.bdate_range("2024-01-01", "2024-12-31").strftime("%Y-%m-%d")
    rows = []
    for i, d in enumerate(days):
        rows.append({"date": d, "ticker": "AAA", "adj_close": 100 * (1.0005 ** i)})
        rows.append({"date": d, "ticker": "BBB", "adj_close": 50.0})
        if i >= 100:
            rows.append({"date": d, "ticker": "NEW", "adj_close": 10 * (1.001 ** (i - 100))})
    ev = pd.DataFrame([{"date": days[60], "ticker": "BBB", "ratio": 0.98},
                       {"date": days[150], "ticker": "BBB", "ratio": 0.98}])
    return pd.DataFrame(rows), ev, days


def test_payout_moves_dividends_to_cash_by_month():
    px, ev, days = frames()
    s = series_from_frames(px, ev)
    w = {"AAA": 0.5, "BBB": 0.5}
    re = simulate(s, w, {}, FREE, "2024-01-01", 1_000_000, band=1.0)
    po = simulate(s, w, {}, FREE, "2024-01-01", 1_000_000, band=1.0, payout=True)
    paid = po.paid[po.paid > 0]
    assert list(paid.index) == [days[60][:7], days[150][:7]]
    # each payout is 2% of the BBB holding, about 500k
    assert paid.iloc[0] == pytest.approx(0.02 * 0.5 * 999_000, rel=1e-3)
    # with no costs and no rebalancing, reinvested value = invested value + cash paid out,
    # up to the dividends' own growth (BBB is flat here, so exactly)
    assert re.equity.iloc[-1] == pytest.approx(po.equity.iloc[-1] + paid.sum(), rel=1e-9)
    inc = income_stats(po, 1_000_000)
    assert 0 < inc["months_with_cash"] < 1


def test_proxy_fills_days_before_listing():
    px, ev, days = frames()
    s = series_from_frames(px, ev)
    ret, pay = spliced(s, "NEW", {"NEW": "BBB"})
    assert ret.iloc[1:100].eq(0).all()          # BBB's flat returns before NEW listed
    assert pay.loc[pd.Timestamp(days[60])] == pytest.approx(0.02)
    res = simulate(s, {"AAA": 0.5, "NEW": 0.5}, {"NEW": "BBB"}, FREE, "2024-01-01", band=1.0)
    assert res.equity.index[0] == pd.Timestamp(days[1])  # first day has no return yet


def test_etf_table_payout_months():
    px, ev, days = frames()
    t = etf_table(series_from_frames(px, ev), ["BBB", "AAA"], 5).set_index("ticker")
    assert t.loc["BBB", "months"] == sorted({int(days[60][5:7]), int(days[150][5:7])})
    assert t.loc["AAA", "last_12m_yield"] == 0
