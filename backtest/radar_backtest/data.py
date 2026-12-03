"""Reads the SQLite file the Go collectors write (schema: internal/store).

Strategies never touch the database or the full tables. Each day they get a
PointInTime view that only holds what was public by that day's close.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

MARKET = "TW"


@dataclass
class MarketData:
    """Wide price frames (date x ticker) plus the long fundamental tables."""

    open: pd.DataFrame        # raw open
    close: pd.DataFrame       # raw close
    adj_open: pd.DataFrame    # open on the dividend/split-adjusted scale
    adj_close: pd.DataFrame
    turnover: pd.DataFrame    # traded value, NTD
    volume: pd.DataFrame      # shares
    companies: pd.DataFrame   # ticker, name, industry, exchange, listed_on, delisted_on
    revenue: pd.DataFrame     # ticker, month, revenue, yoy_pct, mom_pct, announced_on
    flows: pd.DataFrame       # ticker, date, foreign_net, trust_net, dealer_net
    db_path: Path | None = None  # where it was loaded from, for `daily` (issue #102)

    @property
    def calendar(self) -> pd.DatetimeIndex:
        return self.close.index

    def last_traded(self) -> pd.Series:
        """Last date each ticker has a price; later than that it is delisted."""
        return self.close.apply(lambda s: s.last_valid_index())

    def view(self, day: pd.Timestamp) -> "PointInTime":
        return PointInTime(self, day)


class PointInTime:
    """What a strategy may know at the close of `day`.

    Prices up to and including `day`; monthly revenue only from the trading day
    after its announced_on date (the Go collector stores the legal filing
    deadline there); institutional flows up to `day` (published after close).
    """

    def __init__(self, data: MarketData, day: pd.Timestamp):
        self._d = data
        self.day = day

    def _upto(self, frame: pd.DataFrame) -> pd.DataFrame:
        return frame.loc[: self.day]

    @property
    def close(self) -> pd.DataFrame:
        return self._upto(self._d.close)

    @property
    def adj_close(self) -> pd.DataFrame:
        return self._upto(self._d.adj_close)

    @property
    def open(self) -> pd.DataFrame:
        return self._upto(self._d.open)

    @property
    def turnover(self) -> pd.DataFrame:
        return self._upto(self._d.turnover)

    @property
    def volume(self) -> pd.DataFrame:
        return self._upto(self._d.volume)

    def revenue(self) -> pd.DataFrame:
        r = self._d.revenue
        return r[r["announced_on"] < self.day]

    def flows(self) -> pd.DataFrame:
        f = self._d.flows
        return f[f["date"] <= self.day]

    def companies(self) -> pd.DataFrame:
        """Companies listed on `day` (delisted ones included before delisting)."""
        c = self._d.companies
        listed = c["listed_on"].isna() | (c["listed_on"] <= self.day)
        alive = c["delisted_on"].isna() | (c["delisted_on"] > self.day)
        return c[listed & alive]

    def traded_today(self) -> pd.Index:
        row = self._d.close.loc[self.day]
        return row.index[row.notna()]


def _date(col: pd.Series) -> pd.Series:
    """'' means unknown in the Go schema."""
    return pd.to_datetime(col.replace("", None), format="%Y-%m-%d")


def load(db_path: str | Path, tickers: list[str] | None = None, min_coverage: float = 0.9) -> MarketData:
    """Load Taiwan data. `tickers` limits the price load (tests, quick runs).

    The newest day is dropped while it is only partly collected: fewer stocks
    than `min_coverage` of the day before ([paper] min_coverage, issue #60).
    Otherwise every held stock not yet collected would look delisted."""
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"{db_path} not found: run `radar collect` first")
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        where, args = "market = ?", [MARKET]
        if tickers:
            where += f" AND ticker IN ({','.join('?' * len(tickers))})"
            args += tickers
        prices = pd.read_sql_query(
            f"SELECT ticker, date, open, high, low, close, adj_close, volume, turnover FROM prices WHERE {where}",
            con, params=args)
        companies = pd.read_sql_query(
            "SELECT ticker, name, industry, exchange, listed_on, delisted_on FROM companies WHERE market = ?",
            con, params=[MARKET])
        revenue = pd.read_sql_query(
            "SELECT ticker, month, revenue, yoy_pct, mom_pct, announced_on FROM monthly_revenue WHERE market = ?",
            con, params=[MARKET])
        flows = pd.read_sql_query(
            "SELECT ticker, date, foreign_net, trust_net, dealer_net FROM institutional_flows WHERE market = ?",
            con, params=[MARKET])
    finally:
        con.close()

    if prices.empty:
        raise ValueError(f"{db_path} has no Taiwan prices")
    prices["date"] = _date(prices["date"])
    # Suspended or broken rows: no usable close means no trade that day.
    prices = prices[prices["close"] > 0]
    counts = prices.groupby("date").size().sort_index()
    if len(counts) >= 2 and counts.iloc[-1] < min_coverage * counts.iloc[-2]:
        prices = prices[prices["date"] < counts.index[-1]]
    # An open outside the day's low-high range can't have traded (FinMind has
    # tens of thousands of these on TWSE stocks): treat it like a missing open.
    bad_open = prices["high"].gt(0) & prices["low"].gt(0) & (
        prices["open"].gt(prices["high"]) | prices["open"].lt(prices["low"]))
    prices.loc[bad_open, "open"] = 0.0
    wide = {c: prices.pivot(index="date", columns="ticker", values=c).sort_index()
            for c in ("open", "close", "adj_close", "volume", "turnover")}
    adj_close = wide["adj_close"].where(wide["adj_close"] > 0, wide["close"])
    factor = adj_close / wide["close"]
    open_ = wide["open"].where(wide["open"] > 0, wide["close"])

    for col in ("listed_on", "delisted_on"):
        companies[col] = _date(companies[col])
    revenue["month"] = _date(revenue["month"])
    revenue["announced_on"] = _date(revenue["announced_on"])
    # Rows with no announcement date can't be placed in time: never use them.
    revenue = revenue[revenue["announced_on"].notna()].reset_index(drop=True)
    flows["date"] = _date(flows["date"])

    return MarketData(
        open=open_, close=wide["close"], adj_open=open_ * factor, adj_close=adj_close,
        turnover=wide["turnover"], volume=wide["volume"],
        companies=companies, revenue=revenue, flows=flows, db_path=db_path,
    )


# Daily per-stock tables written after the close (issue #102): 融資融券, P/E and
# P/B, foreign holdings. Each is public by that day's evening, so a strategy may
# use the row dated `day` at day's close, like institutional flows.
DAILY_TABLES = {
    "tw_margin": ("margin_balance", "short_balance", "short_sell", "short_buy"),
    "tw_valuations": ("per", "pbr", "dividend_yield"),
    "tw_foreign_holdings": ("foreign_pct", "shares_issued", "limit_pct"),
}
_DAILY: dict[tuple[int, str, str], pd.DataFrame] = {}


def daily(md: MarketData, table: str, col: str) -> pd.DataFrame:
    """`col` of a DAILY_TABLES table as a date x ticker frame on md's calendar
    and tickers (NaN where there is no row), read once per dataset."""
    if col not in DAILY_TABLES.get(table, ()):
        raise ValueError(f"unknown daily column {table}.{col}")
    key = (id(md), table, col)
    if key not in _DAILY:
        if md.db_path is None:
            raise ValueError("MarketData has no db_path to read daily tables from")
        con = sqlite3.connect(f"file:{md.db_path}?mode=ro", uri=True)
        try:
            df = pd.read_sql_query(
                f"SELECT ticker, date, {col} AS v FROM {table} WHERE market = ? AND {col} IS NOT NULL",
                con, params=[MARKET])
        finally:
            con.close()
        df["date"] = _date(df["date"])
        w = df.pivot_table(index="date", columns="ticker", values="v", aggfunc="last")
        _DAILY[key] = w.reindex(index=md.calendar, columns=md.close.columns).astype("float64")
    return _DAILY[key]


def snapshot(db_path: str | Path) -> tuple[str, str]:
    """The newest validated snapshot in the database (`radar validate`, issue
    #44) as (id, commit that collected it); ("unversioned", "") if none."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT id, code_sha FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
    except sqlite3.OperationalError:  # no snapshots table yet
        row = None
    finally:
        con.close()
    return (row[0], row[1]) if row else ("unversioned", "")
