"""Asset allocation backtest (issue #103).

python -m radar_backtest.allocation [--config ../radar.toml] [--start YYYY-MM-DD]

Holds each stage of radar.toml's [allocation] as fixed weights, rebalancing on
the first trading day of a quarter once a holding drifts rebalance_band from its
target. Two ways to treat distributions:

- reinvest: payouts stay in the portfolio (total return; compare with 0050).
- payout:   payouts leave the portfolio as cash, logged by month. This is the
            monthly income calendar: how much cash 1M NTD sent home each month.

Before a fund listed, its [allocation.proxies] stand-in's returns are used, so
the test can start in 2018. Costs are [costs.tw] (commission on buys and sells,
ETF transaction tax on sells). Prices are daily closes; trades fill at the close.
"""

from __future__ import annotations

import argparse
import sqlite3
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import costs as fees
from .config import Costs, load as load_settings

BACKTEST_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Plan:
    stages: dict[str, dict[str, float]]
    buckets: dict[str, str]
    proxies: dict[str, str]
    band: float
    yield_years: int
    paper_stage: str
    withdraw_rate: float
    expected_return: float
    cash_note: str = ""


def load_plan(path: str | Path) -> Plan:
    with Path(path).open("rb") as f:
        raw = tomllib.load(f)["allocation"]
    stages = {k: {t: float(w) for t, w in v.items()} for k, v in raw["stages"].items()}
    for name, w in stages.items():
        if abs(sum(w.values()) - 1) > 1e-6:
            raise ValueError(f"[allocation.stages.{name}] weights sum to {sum(w.values()):.4f}, not 1")
    return Plan(stages=stages, buckets=dict(raw["buckets"]), proxies=dict(raw.get("proxies", {})),
                band=float(raw["rebalance_band"]), yield_years=int(raw["yield_years"]),
                paper_stage=raw["paper_stage"], withdraw_rate=float(raw["withdraw_rate"]),
                expected_return=float(raw["expected_return"]), cash_note=raw.get("cash_note", ""))


@dataclass
class Series:
    """Daily total-return index (adj_close) and payout yields (1 - ratio on ex-days)."""

    adj: pd.DataFrame      # date x ticker
    payout: pd.DataFrame   # date x ticker, 0 except on ex-dividend days


def load_series(db_path: str | Path, tickers: list[str]) -> Series:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    q = ",".join("?" * len(tickers))
    px = pd.read_sql_query(
        f"SELECT date, ticker, adj_close FROM prices WHERE market='TW' AND ticker IN ({q}) "
        "AND adj_close IS NOT NULL AND adj_close > 0", con, params=tickers)
    ev = pd.read_sql_query(
        f"SELECT date, ticker, ratio FROM tw_adj_events WHERE kind='dividend' AND ticker IN ({q})",
        con, params=tickers)
    con.close()
    return series_from_frames(px, ev)


def series_from_frames(px: pd.DataFrame, ev: pd.DataFrame) -> Series:
    px = px.assign(date=pd.to_datetime(px["date"]))
    adj = px.pivot(index="date", columns="ticker", values="adj_close").sort_index()
    pay = pd.DataFrame(0.0, index=adj.index, columns=adj.columns)
    for r in ev.itertuples():
        d = pd.Timestamp(r.date)
        if r.ticker in pay.columns and d in pay.index and 0 < r.ratio < 1:
            pay.loc[d, r.ticker] = 1 - r.ratio
    return Series(adj, pay)


def spliced(s: Series, ticker: str, proxies: dict[str, str]) -> tuple[pd.Series, pd.Series]:
    """Daily total return and payout yield for ticker, its proxy filling the days before it listed."""
    ret = s.adj[ticker].pct_change() if ticker in s.adj else pd.Series(np.nan, index=s.adj.index)
    pay = s.payout[ticker] if ticker in s.payout else pd.Series(0.0, index=s.adj.index)
    first = s.adj[ticker].first_valid_index() if ticker in s.adj else None
    p = proxies.get(ticker)
    if p and p != ticker:
        pret, ppay = spliced(s, p, proxies)
        before = s.adj.index <= first if first is not None else np.ones(len(s.adj.index), bool)
        ret = ret.where(~before, pret)
        pay = pay.where(~before, ppay)
    return ret, pay.fillna(0.0)


@dataclass
class Result:
    stage: str
    mode: str
    equity: pd.Series                 # portfolio value (payout mode: excluding cash paid out)
    paid: pd.Series                   # cash paid out per month (payout mode), NTD
    trades: int = 0
    cost: float = 0.0
    weights: dict = field(default_factory=dict)


def simulate(s: Series, weights: dict[str, float], proxies: dict[str, str], costs: Costs,
             start: str, capital: float = 1_000_000, band: float = 0.05, payout: bool = False,
             stage: str = "") -> Result:
    cols = {t: spliced(s, t, proxies) for t in weights}
    ret = pd.DataFrame({t: c[0] for t, c in cols.items()})
    pay = pd.DataFrame({t: c[1] for t, c in cols.items()})
    ret = ret[ret.index >= pd.Timestamp(start)]
    pay = pay.loc[ret.index]
    usable = ret.notna().all(axis=1)
    if not usable.any():
        raise ValueError(f"no day from {start} with prices for all of {sorted(weights)}")
    ret, pay = ret[usable.idxmax():], pay[usable.idxmax():]

    w = pd.Series(weights)
    val = pd.Series(0.0, index=w.index)
    cash = capital
    eq, paid = [], {}
    trades, cost = 0, 0.0
    last_q = None

    def trade_to(total: float):
        nonlocal val, cash, trades, cost
        target = w * total
        for t in w.index:
            diff = target[t] - val[t]
            if abs(diff) < 1:
                continue
            c = fees.commission(costs, abs(diff)) + (fees.sell_tax(costs, -diff, True) if diff < 0 else 0)
            val[t] += diff
            cash -= diff + c
            trades += 1
            cost += c

    for i, d in enumerate(ret.index):
        if i:
            r = ret.loc[d].fillna(0.0)
            y = pay.loc[d]
            before = val.copy()
            val = val * (1 + r)
            if payout:
                out = (before * y).sum()        # cash per share x shares, at the prior close
                val = val - before * y          # what stays invested is the price-only move
                if out:
                    m = d.strftime("%Y-%m")
                    paid[m] = paid.get(m, 0.0) + out
        q = (d.year, (d.month - 1) // 3)
        total = val.sum() + cash
        if i == 0:
            trade_to(total * 0.999)              # keep a sliver of cash for fees
        elif q != last_q:
            drift = (val / val.sum() - w).abs().max()
            if drift > band:
                trade_to(total * 0.999)
        last_q = q
        eq.append(val.sum() + cash)
    equity = pd.Series(eq, index=ret.index)
    months = pd.period_range(ret.index[0], ret.index[-1], freq="M").strftime("%Y-%m")
    return Result(stage, "payout" if payout else "reinvest", equity,
                  pd.Series({m: paid.get(m, 0.0) for m in months}), trades, cost, dict(weights))


def stats(eq: pd.Series, paid: pd.Series | None = None) -> dict:
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    total = eq.iloc[-1] + (paid.sum() if paid is not None else 0)
    dd = (eq / eq.cummax() - 1).min()
    vol = eq.pct_change().std() * np.sqrt(252)
    return {"start": eq.index[0].date().isoformat(), "end": eq.index[-1].date().isoformat(),
            "cagr": (total / eq.iloc[0]) ** (1 / yrs) - 1 if yrs > 0 else 0.0,
            "max_drawdown": float(dd), "vol": float(vol)}


def income_stats(res: Result, capital: float) -> dict:
    """Cash paid per month and per year, on the money first put in (not reinvested)."""
    p = res.paid
    full = p.iloc[1:-1] if len(p) > 2 else p    # first and last months are partial
    by_year = p.groupby(p.index.str[:4]).sum()
    years = by_year.iloc[1:-1] if len(by_year) > 2 else by_year
    return {"months_with_cash": float((full > 0).mean()) if len(full) else 0.0,
            "median_month": float(full.median()) if len(full) else 0.0,
            "min_month": float(full.min()) if len(full) else 0.0,
            "yearly_yield_on_start": (years / capital).round(4).to_dict(),
            "by_calendar_month": (full.groupby(full.index.str[5:7]).mean() / capital).round(5).to_dict()}


def etf_table(s: Series, tickers: list[str], years: int) -> pd.DataFrame:
    """Per fund: planning yield (average yearly payout over `years`), last 12 months, payout months."""
    rows = []
    end = s.adj.index[-1]
    for t in tickers:
        if t not in s.adj or s.adj[t].dropna().empty:
            continue
        y = s.payout[t]
        last12 = y[y.index > end - pd.DateOffset(years=1)].sum()
        since = max(end - pd.DateOffset(years=years), s.adj[t].first_valid_index())
        span = (end - since).days / 365.25
        plan = y[y.index > since].sum() / span if span >= 1 else last12
        months = sorted({d.month for d in y[(y > 0) & (y.index > end - pd.DateOffset(years=2))].index})
        rows.append({"ticker": t, "listed": s.adj[t].first_valid_index().date().isoformat(),
                     "planning_yield": plan, "last_12m_yield": last12, "months": months})
    return pd.DataFrame(rows)


def report(plan: Plan, s: Series, costs: Costs, start: str, bench: str = "0050") -> str:
    capital = 1_000_000
    tickers = sorted({t for w in plan.stages.values() for t in w})
    lines = [f"# Allocation backtest from {start}", "",
             "Per 1,000,000 NTD. Rebalanced at quarter starts when a holding drifts "
             f"{plan.band:.0%} from target. Proxies before listing: "
             + ", ".join(f"{k}←{v}" for k, v in plan.proxies.items()) + ".", "",
             "## Funds", "", "| Fund | Bucket | Listed | Planning yield | Last 12 months | Pays in |",
             "|---|---|---|---|---|---|"]
    for r in etf_table(s, tickers + [bench] * (bench not in tickers), plan.yield_years).itertuples():
        lines.append(f"| {r.ticker} | {plan.buckets.get(r.ticker, 'benchmark')} | {r.listed} | "
                     f"{r.planning_yield:.1%} | {r.last_12m_yield:.1%} | "
                     f"{', '.join(str(m) for m in r.months) or 'none'} |")
    lines += ["", "## Stages", "",
              "| Stage | CAGR (reinvested) | Worst drop | Volatility | Cash paid / year on 1M "
              "(payout mode, by year) | Months with cash | Smallest month |",
              "|---|---|---|---|---|---|---|"]
    b = s.adj[bench]
    b = b[b.index >= pd.Timestamp(start)].dropna()
    for name, w in plan.stages.items():
        re = simulate(s, w, plan.proxies, costs, start, capital, plan.band, False, name)
        po = simulate(s, w, plan.proxies, costs, start, capital, plan.band, True, name)
        st, inc = stats(re.equity), income_stats(po, capital)
        yy = ", ".join(f"{k} {v:.1%}" for k, v in inc["yearly_yield_on_start"].items())
        lines.append(f"| {name} | {st['cagr']:.1%} | {st['max_drawdown']:.1%} | {st['vol']:.1%} | {yy} | "
                     f"{inc['months_with_cash']:.0%} | {inc['min_month']:,.0f} |")
    bst = stats(b[b.index >= re.equity.index[0]])
    lines.append(f"| {bench} only | {bst['cagr']:.1%} | {bst['max_drawdown']:.1%} | {bst['vol']:.1%} | | | |")
    lines += ["", f"Period: {bst['start']} to {bst['end']}."]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(prog="radar_backtest.allocation", description=__doc__)
    ap.add_argument("--config", default=str(BACKTEST_DIR.parent / "radar.toml"))
    ap.add_argument("--start", default="2018-03-01")
    args = ap.parse_args()
    settings = load_settings(args.config)
    plan = load_plan(args.config)
    tickers = sorted({t for w in plan.stages.values() for t in w} | set(plan.proxies.values()) | {settings.benchmark})
    s = load_series(settings.db_path, tickers)
    print(report(plan, s, settings.costs, args.start, settings.benchmark))


if __name__ == "__main__":
    main()
