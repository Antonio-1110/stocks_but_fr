"""The issue #102 strategies on made-up prices. Numbers are synthetic, not
real. Opens equal closes, so a signal at one close fills at the next day."""

import sqlite3

import pandas as pd

from strategies import cheap_momentum, foreign_climb, revenue_surprise, short_squeeze

from .test_active_strategies import DAYS, build, cycles, run

DAILY = """
CREATE TABLE tw_margin (market TEXT, ticker TEXT, date TEXT, margin_buy INTEGER, margin_sell INTEGER,
  margin_balance INTEGER, short_sell INTEGER, short_buy INTEGER, short_balance INTEGER,
  offset_lots INTEGER, note TEXT DEFAULT '', PRIMARY KEY (market, ticker, date));
CREATE TABLE tw_valuations (market TEXT, ticker TEXT, date TEXT, per REAL, pbr REAL,
  dividend_yield REAL, PRIMARY KEY (market, ticker, date));
CREATE TABLE tw_foreign_holdings (market TEXT, ticker TEXT, date TEXT, shares_issued INTEGER,
  foreign_shares INTEGER, foreign_pct REAL, limit_pct REAL, PRIMARY KEY (market, ticker, date));
"""


def add_daily(db, margin=(), valuations=(), holdings=()):
    """margin: (ticker, margin_balance, short_balance); valuations: (ticker, per, pbr);
    holdings: (ticker, [foreign_pct per day]). The same value every day unless a list."""
    con = sqlite3.connect(db)
    con.executescript(DAILY)
    days = [d.strftime("%Y-%m-%d") for d in DAYS]
    for t, mb, sb in margin:
        con.executemany("INSERT INTO tw_margin VALUES ('TW',?,?,0,0,?,0,0,?,0,'')",
                        [(t, d, mb, sb) for d in days])
    for t, per, pbr in valuations:
        con.executemany("INSERT INTO tw_valuations VALUES ('TW',?,?,?,?,0)",
                        [(t, d, per, pbr) for d in days])
    for t, pcts in holdings:
        con.executemany("INSERT INTO tw_foreign_holdings VALUES ('TW',?,?,0,0,?,100)",
                        [(t, d, p) for d, p in zip(days, pcts)])
    con.commit()
    con.close()
    return db


FLAT = [100.0] * 60
UP = FLAT + [100.0 * 1.01 ** i for i in range(1, 40)]


def test_short_squeeze_buys_the_shorted_breakout(tmp_path):
    """2001 and 2002 both break out on day 60; only 2001 is heavily shorted.
    2003 is heavily shorted but never breaks out."""
    db = build(tmp_path / "radar.db", {"2001": UP, "2002": UP, "2003": FLAT, "0050": [50.0]})
    add_daily(db, margin=[("2001", 5000, 2000), ("2002", 5000, 100), ("2003", 5000, 3000)])
    params = {"min_adv_ntd": 1e6, "adv_days": 5, "hold_days": 10}
    strat, _ = run(db, short_squeeze.make, params, end=DAYS[90])
    got = cycles(strat)
    assert got[0][:2] == ("2001", DAYS[61].date().isoformat())
    assert {t for t, *_ in got} == {"2001"}


def test_foreign_climb_needs_every_week_up(tmp_path):
    """2001's foreign % rises every week; 2002 rises more in total but fell one week."""
    n = len(DAYS)
    steady = [10 + 0.1 * i for i in range(n)]
    jumpy = [10 + (0.5 * i if i % 20 < 15 else 0.5 * i - 8) for i in range(n)]
    db = build(tmp_path / "radar.db", {"2001": [100.0], "2002": [100.0], "0050": [50.0]})
    add_daily(db, holdings=[("2001", steady), ("2002", jumpy)])
    params = {"min_adv_ntd": 1e6, "adv_days": 5, "max_positions": 1, "exit_rank": 1}
    strat, _ = run(db, foreign_climb.make, params, end=DAYS[60])
    assert cycles(strat)[0][0] == "2001"


def test_cheap_momentum_prefers_the_cheap_stock_at_its_high(tmp_path):
    """2001 and 2002 sit at their highs; 2001 is cheaper. 2003 is cheapest but
    far below its high."""
    rising = [100.0 * 1.002 ** i for i in range(len(DAYS))]
    db = build(tmp_path / "radar.db", {
        "2001": rising, "2002": rising,
        "2003": [200.0 - 0.3 * i for i in range(len(DAYS))], "0050": [50.0]})
    add_daily(db, valuations=[("2001", 8.0, 0.9), ("2002", 40.0, 5.0), ("2003", 4.0, 0.4)])
    params = {"min_adv_ntd": 1e6, "adv_days": 5, "max_positions": 1, "exit_rank": 1, "high_days": 50}
    strat, _ = run(db, cheap_momentum.make, params, end=DAYS[80])
    assert cycles(strat)[0][0] == "2001"


def test_revenue_surprise_against_the_seasonal_norm():
    """A December that is always double: no surprise. A December triple: +50%."""
    months = pd.date_range("2016-01-01", "2018-12-01", freq="MS")
    seasonal = [200.0 if m.month == 12 else 100.0 for m in months]
    jump = seasonal[:-1] + [300.0]
    wide = pd.DataFrame({"A": seasonal, "B": jump}, index=months)
    s = revenue_surprise.surprise(wide).loc["2018-12-01"]
    assert abs(s["A"]) < 1e-9
    assert abs(s["B"] - 0.5) < 1e-9


def test_revenue_surprise_buys_after_the_deadline(tmp_path):
    rev = []
    for m in pd.date_range("2016-01-01", "2019-03-01", freq="MS"):
        announced = (m + pd.offsets.MonthBegin(1)).replace(day=10).strftime("%Y-%m-%d")
        big = m == pd.Timestamp("2019-03-01")
        rev += [("2001", m.strftime("%Y-%m-%d"), 3e8 if big else 1e8, 200.0 if big else 0.0, announced),
                ("2002", m.strftime("%Y-%m-%d"), 1e8, 0.0, announced)]
    db = build(tmp_path / "radar.db", {"2001": [100.0], "2002": [100.0], "0050": [50.0]}, revenue=rev)
    params = {"min_adv_ntd": 1e6, "adv_days": 5}
    strat, _ = run(db, revenue_surprise.make, params, end=DAYS[120])
    got = cycles(strat)
    assert [t for t, *_ in got] == ["2001"]
    assert got[0][1] >= "2019-04-10"


def test_unknown_keys_are_rejected():
    for make in (short_squeeze.make, foreign_climb.make, cheap_momentum.make, revenue_surprise.make):
        try:
            make({"nope": 1}, None)
        except ValueError:
            continue
        raise AssertionError(f"{make} accepted an unknown key")
