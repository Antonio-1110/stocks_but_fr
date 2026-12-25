"""Leaderboard of the laptop suite: reads data/lab.db, prints a table and
writes one self-contained HTML page (no network assets).

    python -m radar_backtest.leaderboard [--db data/lab.db] [--batch latest|all|"YYYY-MM-DD HH:MM:SS"]
                                         [--out reports/index.html] [--open]

lab.db holds `backtest_runs` (results.save) and `lab_jobs` (one row per job
the suite ran, with the ids of the backtest_runs rows it wrote). The database
is opened read-only. Parameters are tuned on the design period, so the page
ranks by test excess CAGR; sweeps are ranked by design Sharpe only.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sqlite3
import sys
import webbrowser
from pathlib import Path

BACKTEST_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = BACKTEST_DIR.parent / "data" / "lab.db"
DEFAULT_OUT = BACKTEST_DIR / "reports" / "index.html"
BENCH = "0050"


class LabError(Exception):
    """Something the user can fix; main() prints it and exits 1."""


# ---------------------------------------------------------------- loading

def _rows(con: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    cur = con.execute(sql, args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _json(text, default):
    try:
        v = json.loads(text) if text else default
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def load(db: Path) -> tuple[list[dict], dict[int, dict]]:
    """(lab_jobs rows oldest first, backtest_runs by id). Read-only."""
    if not Path(db).is_file():
        raise LabError(f"{db} does not exist. Run `bt run` first.")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        try:
            jobs = _rows(con, "SELECT * FROM lab_jobs ORDER BY batch, id")
        except sqlite3.OperationalError:
            raise LabError(f"{db} has no lab_jobs table. Run `bt run` first.")
        try:
            runs = {r["id"]: r for r in _rows(con, "SELECT * FROM backtest_runs")}
        except sqlite3.OperationalError:
            runs = {}
    finally:
        con.close()
    for j in jobs:
        j["overrides"] = _json(j.get("overrides"), {})
        j["run_ids"] = _json(j.get("run_ids"), [])
    return jobs, runs


# ---------------------------------------------------------------- shaping

def _num(v):
    return v if isinstance(v, (int, float)) and v == v else None


def excess(r: dict | None):
    """Excess CAGR over the benchmark: the stored column, else the difference."""
    if not r:
        return None
    e = _num(r.get("excess_cagr"))
    if e is not None:
        return e
    c, b = _num(r.get("cagr")), _num(r.get("bench_cagr"))
    return None if c is None or b is None else c - b


def periods(job: dict, runs: dict[int, dict]) -> dict[str, dict]:
    """period -> backtest_runs row of this job (the last one per period)."""
    out = {}
    for rid in job["run_ids"]:
        r = runs.get(rid)
        if r:
            out[r["period"]] = r
    return out


def select(jobs: list[dict], batch: str) -> dict:
    """Pick what to show. `latest`: newest result of every run job, the newest
    sweep batch of every strategy. `all`: everything. Else: that batch."""
    ok_runs = [j for j in jobs if j["kind"] == "run" and j["status"] == "ok"]
    sweeps = [j for j in jobs if j["kind"] == "sweep" and j["status"] == "ok"]
    failed = [j for j in jobs if j["status"] == "failed"]
    if batch == "all":
        pass
    elif batch == "latest":
        newest = {}
        for j in ok_runs:  # jobs come ordered oldest first
            newest[j["job"]] = j
        ok_runs = list(newest.values())
        last = {}
        for j in sweeps:
            last[j["strategy"]] = max(last.get(j["strategy"], ""), j["batch"])
        sweeps = [j for j in sweeps if j["batch"] == last[j["strategy"]]]
        # A failure counts while nothing newer of that job succeeded.
        done = {}
        for j in jobs:
            if j["status"] == "ok":
                done[(j["kind"], j["job"])] = max(done.get((j["kind"], j["job"]), ""), j["batch"])
        failed = [j for j in failed if j["batch"] > done.get((j["kind"], j["job"]), "")]
    else:
        ok_runs = [j for j in ok_runs if j["batch"] == batch]
        sweeps = [j for j in sweeps if j["batch"] == batch]
        failed = [j for j in failed if j["batch"] == batch]
    return {"runs": ok_runs, "sweeps": sweeps, "failed": failed}


def history(jobs: list[dict], runs: dict[int, dict]) -> dict[str, list[tuple[str, float | None]]]:
    """job -> [(batch, test CAGR)] over every batch, oldest first."""
    out: dict[str, list] = {}
    for j in jobs:
        if j["kind"] != "run" or j["status"] != "ok":
            continue
        t = periods(j, runs).get("test")
        out.setdefault(j["job"], []).append((j["batch"], _num(t.get("cagr")) if t else None))
    return out


def mixed(jobs: list[dict], runs: dict[int, dict]) -> dict[str, list[str]]:
    """Distinct data snapshots and code versions among the shown jobs."""
    snaps, codes = set(), set()
    for j in jobs:
        rows = list(periods(j, runs).values())
        snaps.add(next((r.get("snapshot") for r in rows if r.get("snapshot")), None) or j.get("snapshot") or "")
        codes.add(next((r.get("code") for r in rows if r.get("code")), None) or j.get("code") or "")
    return {"snapshot": sorted(s for s in snaps if s), "code": sorted(c for c in codes if c)}


def table_rows(jobs: list[dict], runs: dict[int, dict]) -> list[dict]:
    rows = []
    for j in jobs:
        p = periods(j, runs)
        d, t = p.get("design"), p.get("test")
        ed, et = excess(d), excess(t)
        rows.append({
            "job": j["job"], "batch": j["batch"], "design": d, "test": t,
            "ex_design": ed, "ex_test": et, "overrides": j["overrides"],
            "flag": ed is not None and et is not None and ed > 0 and et <= 0,
            "report": (t or d or {}).get("report"), "job_row": j,
        })
    rows.sort(key=lambda r: (r["ex_test"] is None, -(r["ex_test"] or 0), r["job"]))
    return rows


def bench_row(runs_rows: list[dict]) -> dict:
    """The 0050 reference, from the benchmark columns of the newest shown run."""
    out = {"design": None, "test": None}
    for per in ("design", "test"):
        for r in runs_rows:
            x = r[per]
            if x and _num(x.get("bench_cagr")) is not None:
                out[per] = x
    return out


def sweep_tables(jobs: list[dict], runs: dict[int, dict]) -> list[dict]:
    """One table per (sweep batch, strategy), ranked by DESIGN Sharpe only."""
    groups: dict[tuple, list] = {}
    for j in jobs:
        groups.setdefault((j["batch"], j["strategy"]), []).append(j)
    out = []
    for (batch, strategy), js in sorted(groups.items(), reverse=True):
        rows = []
        for j in js:
            p = periods(j, runs)
            d, t = p.get("design"), p.get("test")
            rows.append({"job": j["job"], "overrides": j["overrides"], "current": not j["overrides"],
                         "design": d, "test": t, "sharpe": _num(d.get("sharpe")) if d else None})
        rows.sort(key=lambda r: (r["sharpe"] is None, -(r["sharpe"] or 0), r["job"]))
        out.append({"batch": batch, "strategy": strategy, "rows": rows})
    return out


# ---------------------------------------------------------------- formatting

DASH = "\u2013"


def pct(v, signed=False) -> str:
    v = _num(v)
    return DASH if v is None else f"{v * 100:{'+' if signed else ''}.1f}%"


def f2(v) -> str:
    v = _num(v)
    return DASH if v is None else f"{v:.2f}"


def integer(v) -> str:
    v = _num(v)
    return DASH if v is None else f"{int(v):,}"


def get(row: dict | None, key: str):
    return None if row is None else row.get(key)


def fmt_overrides(o: dict) -> str:
    return "current settings" if not o else ", ".join(f"{k}={v}" for k, v in sorted(o.items()))


# ---------------------------------------------------------------- terminal

def text(rows: list[dict], bench: dict, sweeps: list[dict], failed: list[dict], warnings: list[str]) -> str:
    out = []
    head = ["strategy", "ex.test", "ex.design", "CAGR d", "CAGR t", "maxDD t", "Sharpe t", "trades t", "win t", "turn/y t"]
    lines = [head]
    for r in rows:
        d, t = r["design"], r["test"]
        lines.append([r["job"] + (" !" if r["flag"] else ""), pct(r["ex_test"], True), pct(r["ex_design"], True),
                      pct(get(d, "cagr")), pct(get(t, "cagr")), pct(get(t, "max_drawdown")),
                      f2(get(t, "sharpe")), integer(get(t, "trades")), pct(get(t, "win_rate")),
                      f2(get(t, "annual_turnover"))])
    if rows:
        bd, bt = bench["design"], bench["test"]
        lines.append([BENCH + " (benchmark)", DASH, DASH, pct(get(bd, "bench_cagr")), pct(get(bt, "bench_cagr")),
                      pct(get(bt, "bench_max_drawdown")), f2(get(bt, "bench_sharpe")), DASH, DASH, DASH])
    if rows:
        out.append(_grid(lines))
        if any(r["flag"] for r in rows):
            out.append("! beat 0050 in design but not in test")
    else:
        out.append("No successful run jobs to show.")
    for w in warnings:
        out.append("WARNING: " + w)
    for s in sweeps:
        out.append(f"\nSweep {s['strategy']} ({s['batch']}), ranked by design Sharpe only:")
        ls = [["settings", "Sharpe d", "CAGR d", "Sharpe t", "CAGR t"]]
        for r in s["rows"]:
            ls.append([("* " if r["current"] else "") + fmt_overrides(r["overrides"]),
                       f2(get(r["design"], "sharpe")), pct(get(r["design"], "cagr")),
                       f2(get(r["test"], "sharpe")), pct(get(r["test"], "cagr"))])
        out.append(_grid(ls))
    if sweeps:
        out.append("Picking by the test columns is overfitting.")
    for j in failed:
        out.append(f"FAILED {j['kind']} {j['job']} ({j['batch']}): " + _last_line(j.get("error")))
    return "\n".join(out)


def _last_line(err) -> str:
    lines = [x for x in (err or "").strip().splitlines() if x.strip()]
    return lines[-1][:200] if lines else "(no message)"


def _grid(lines: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in lines) for i in range(len(lines[0]))]
    out = []
    for n, r in enumerate(lines):
        out.append("  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(r, widths))))
        if n == 0:
            out.append("  ".join("-" * w for w in widths))
    return "\n".join(out)


# ---------------------------------------------------------------- html

E = html.escape

CSS = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1b1f24;--mute:#5b6570;--line:#d8dde3;--panel:#f5f7f9;--hl:#fff4c2;--warn:#fbe9e7;--warnfg:#8a2c1e;--good:#18794e;--bad:#b3261e;--link:#0b57d0}
@media(prefers-color-scheme:dark){:root{--bg:#14171a;--fg:#e4e7ea;--mute:#98a2ad;--line:#2c333a;--panel:#1c2125;--hl:#4a3f12;--warn:#3a1f1b;--warnfg:#ffb4a8;--good:#5dd39e;--bad:#ff8a80;--link:#8ab4f8}}
*{box-sizing:border-box}body{margin:0 auto;max-width:1100px;padding:1rem;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif}
h1{font-size:1.4rem;margin:.2rem 0 .6rem}h2{font-size:1.1rem;margin:1.8rem 0 .4rem}
a{color:var(--link)}.meta{display:flex;flex-wrap:wrap;gap:.3rem 1.4rem;color:var(--mute);margin:0 0 .8rem}.meta b{color:var(--fg);font-weight:600}
.note{color:var(--mute);font-size:.9rem;margin:.2rem 0 .6rem}.warn{background:var(--warn);color:var(--warnfg);padding:.6rem .8rem;border-radius:6px;margin:.6rem 0}
.wrap{overflow-x:auto;border:1px solid var(--line);border-radius:6px}table{border-collapse:collapse;width:100%;font-size:.9rem}
th,td{padding:.35rem .6rem;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}tr:last-child td{border-bottom:0}
th{background:var(--panel);font-weight:600}th[data-sort]{cursor:pointer}th.sorted::after{content:" \\2193"}th.sorted.asc::after{content:" \\2191"}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}tr.hl td{background:var(--hl)}tr.ref td{color:var(--mute);font-style:italic}
.pos{color:var(--good)}.neg{color:var(--bad)}.flag{color:var(--bad);font-weight:600}.err{white-space:pre-wrap;font-family:ui-monospace,monospace;font-size:.85rem}
svg.spark{vertical-align:middle}svg.spark polyline{fill:none;stroke:var(--link);stroke-width:1.5}svg.spark circle{fill:var(--link)}
footer{margin-top:2rem;color:var(--mute);font-size:.85rem}
"""

JS = """
document.querySelectorAll('table.sortable').forEach(function(t){
 t.querySelectorAll('th[data-sort]').forEach(function(th,i){
  th.addEventListener('click',function(){
   var asc=th.classList.contains('sorted')&&!th.classList.contains('asc');
   t.querySelectorAll('th').forEach(function(x){x.classList.remove('sorted','asc')});
   th.classList.add('sorted');if(asc)th.classList.add('asc');
   var idx=Array.prototype.indexOf.call(th.parentNode.children,th),body=t.tBodies[0];
   var rows=Array.prototype.slice.call(body.rows).filter(function(r){return !r.classList.contains('ref')});
   var ref=Array.prototype.slice.call(body.rows).filter(function(r){return r.classList.contains('ref')});
   function key(r){var c=r.cells[idx];var v=c.getAttribute('data-v');if(v===null)v=c.textContent;return v}
   rows.sort(function(a,b){var x=key(a),y=key(b),nx=x===''||isNaN(x),ny=y===''||isNaN(y);
    if(nx||ny){if(nx&&ny)return x.localeCompare(y)*(asc?1:-1);return nx?1:-1}
    return (x-y)*(asc?1:-1)});
   rows.concat(ref).forEach(function(r){body.appendChild(r)});
  });
 });
});
"""


def _td(text_: str, v=None, cls: str = "n") -> str:
    data = "" if v is None else f' data-v="{v:.8g}"'
    return f'<td class="{cls}"{data}>{E(text_)}</td>'


def _signed(v, text_: str) -> str:
    v = _num(v)
    cls = "n" + (" pos" if v and v > 0 else " neg" if v and v < 0 else "")
    return _td(text_, v, cls)


def _num_td(v, text_: str) -> str:
    return _td(text_, _num(v))


def _th(label: str, num: bool = True, sort: bool = True, title: str = "") -> str:
    a = (' class="n"' if num else "") + (" data-sort" if sort else "") + (f' title="{E(title)}"' if title else "")
    return f"<th{a}>{E(label)}</th>"


def spark(points: list[tuple[str, float | None]]) -> str:
    vals = [(b, v) for b, v in points if v is not None]
    if len(vals) < 2:
        return ""
    w, h, pad = 120, 28, 3
    lo, hi = min(v for _, v in vals), max(v for _, v in vals)
    span = (hi - lo) or 1.0
    xy = [(pad + i * (w - 2 * pad) / (len(vals) - 1), h - pad - (v - lo) / span * (h - 2 * pad))
          for i, (_, v) in enumerate(vals)]
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    title = "; ".join(f"{b}: {pct(v)}" for b, v in vals)
    return (f'<svg class="spark" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" '
            f'aria-label="test CAGR by batch"><title>{E(title)}</title><polyline points="{pts}"/>'
            f'<circle cx="{xy[-1][0]:.1f}" cy="{xy[-1][1]:.1f}" r="2.5"/></svg>')


def report_link(row: dict, out_dir: Path) -> str:
    """Relative link to the run's HTML report, if the file exists."""
    path = row.get("report")
    if not path:
        return DASH
    md = Path(path)
    if not md.is_absolute():
        md = BACKTEST_DIR / md
    page = md.with_suffix(".html")
    if not page.is_file():
        return DASH
    rel = os.path.relpath(page, out_dir).replace(os.sep, "/")
    return f'<a href="{E(rel, quote=True)}">report</a>'


def page(rows, bench, sweeps, failed, hist, warnings, head: dict, out_dir: Path, scope: str) -> str:
    p = []
    p.append(f"<h1>Backtest leaderboard</h1><p class='meta'>"
             f"<span>Data snapshot <b>{E(head['snapshot'] or DASH)}</b></span>"
             f"<span>Last data day <b>{E(head['data_end'] or DASH)}</b></span>"
             f"<span>Code <b>{E(head['code'] or DASH)}</b></span>"
             f"<span>Batch <b>{E(head['batch'] or DASH)}</b></span>"
             f"<span>Showing <b>{E(scope)}</b></span></p>")
    for w in warnings:
        p.append(f'<div class="warn" role="alert">{E(w)}</div>')

    p.append("<h2>Strategies</h2>")
    if not rows:
        p.append("<p class='note'>No successful run jobs to show.</p>")
    else:
        p.append("<p class='note'>Sorted by test excess CAGR: parameters were tuned on the design period, "
                 "so the test period is the judge. Excess CAGR is CAGR minus the 0050 benchmark's. "
                 "Click a column to sort. A red mark means it beat 0050 in design but not in test.</p>")
        show_batch = len({r["batch"] for r in rows}) > 1
        p.append('<div class="wrap"><table class="sortable"><thead><tr>'
                 + _th("Strategy", False) + (_th("Batch", False) if show_batch else "")
                 + _th("Test excess", title="Test CAGR minus 0050") + _th("Design excess")
                 + _th("CAGR design") + _th("CAGR test") + _th("Max DD design") + _th("Max DD test")
                 + _th("Sharpe design") + _th("Sharpe test") + _th("Trades test") + _th("Win rate test")
                 + _th("Turnover/yr test") + _th("Report", False, False) + "</tr></thead><tbody>")
        for r in rows:
            d, t = r["design"], r["test"]
            flag = ' <span class="flag" title="beat 0050 in design, not in test">&#9873; overfit?</span>' if r["flag"] else ""
            p.append("<tr><td>" + E(r["job"]) + flag + "</td>"
                     + (f"<td>{E(r['batch'])}</td>" if show_batch else "")
                     + _signed(r["ex_test"], pct(r["ex_test"], True)) + _signed(r["ex_design"], pct(r["ex_design"], True))
                     + _num_td(get(d, "cagr"), pct(get(d, "cagr"))) + _num_td(get(t, "cagr"), pct(get(t, "cagr")))
                     + _num_td(get(d, "max_drawdown"), pct(get(d, "max_drawdown")))
                     + _num_td(get(t, "max_drawdown"), pct(get(t, "max_drawdown")))
                     + _num_td(get(d, "sharpe"), f2(get(d, "sharpe"))) + _num_td(get(t, "sharpe"), f2(get(t, "sharpe")))
                     + _num_td(get(t, "trades"), integer(get(t, "trades")))
                     + _num_td(get(t, "win_rate"), pct(get(t, "win_rate")))
                     + _num_td(get(t, "annual_turnover"), f2(get(t, "annual_turnover")))
                     + "<td>" + report_link(t or d or {}, out_dir) + "</td></tr>")
        bd, bt = bench["design"], bench["test"]
        p.append("<tr class='ref'><td>" + BENCH + " (benchmark)</td>" + ("<td></td>" if show_batch else "")
                 + "<td class='n'></td><td class='n'></td>"
                 + _num_td(get(bd, "bench_cagr"), pct(get(bd, "bench_cagr")))
                 + _num_td(get(bt, "bench_cagr"), pct(get(bt, "bench_cagr")))
                 + _num_td(get(bd, "bench_max_drawdown"), pct(get(bd, "bench_max_drawdown")))
                 + _num_td(get(bt, "bench_max_drawdown"), pct(get(bt, "bench_max_drawdown")))
                 + _num_td(get(bd, "bench_sharpe"), f2(get(bd, "bench_sharpe")))
                 + _num_td(get(bt, "bench_sharpe"), f2(get(bt, "bench_sharpe")))
                 + "<td class='n'></td><td class='n'></td><td class='n'></td><td></td></tr>")
        p.append("</tbody></table></div>")

    if sweeps:
        p.append("<h2>Sweeps</h2><p class='note'>Ranked by design Sharpe only. The test columns are shown to "
                 "check the result, not to choose it: choosing by the test column is overfitting. "
                 "The highlighted row is the current settings.</p>")
        for s in sweeps:
            p.append(f"<h3>{E(s['strategy'])} <span class='note'>batch {E(s['batch'])}</span></h3>"
                     '<div class="wrap"><table><thead><tr>' + _th("Rank", True, False) + _th("Settings", False, False)
                     + _th("Sharpe design", True, False) + _th("CAGR design", True, False)
                     + _th("Excess design", True, False) + _th("Sharpe test", True, False)
                     + _th("CAGR test", True, False) + _th("Excess test", True, False)
                     + "</tr></thead><tbody>")
            for n, r in enumerate(s["rows"], 1):
                d, t = r["design"], r["test"]
                p.append(f"<tr{' class=hl' if r['current'] else ''}><td class='n'>{n}</td><td>"
                         + E(fmt_overrides(r["overrides"])) + "</td>"
                         + _num_td(get(d, "sharpe"), f2(get(d, "sharpe"))) + _num_td(get(d, "cagr"), pct(get(d, "cagr")))
                         + _signed(excess(d), pct(excess(d), True))
                         + _num_td(get(t, "sharpe"), f2(get(t, "sharpe"))) + _num_td(get(t, "cagr"), pct(get(t, "cagr")))
                         + _signed(excess(t), pct(excess(t), True)) + "</tr>")
            p.append("</tbody></table></div>")

    if failed:
        p.append("<h2>Failed jobs</h2><div class='wrap'><table><thead><tr>" + _th("Job", False, False)
                 + _th("Kind", False, False) + _th("Batch", False, False) + _th("Error", False, False)
                 + "</tr></thead><tbody>")
        for j in failed:
            p.append(f"<tr><td>{E(j['job'] or '')}</td><td>{E(j['kind'] or '')}</td><td>{E(j['batch'] or '')}</td>"
                     f"<td class='err' style='white-space:pre-wrap'>{E((j.get('error') or '(no message)').strip())}</td></tr>")
        p.append("</tbody></table></div>")

    if hist:
        p.append("<h2>History</h2><p class='note'>Test CAGR of each run job over past batches, oldest left. "
                 "Hover for values.</p><div class='wrap'><table><thead><tr>" + _th("Strategy", False, False)
                 + _th("Batches", True, False) + _th("Trend", False, False) + _th("Latest test CAGR", True, False)
                 + "</tr></thead><tbody>")
        for job, pts in sorted(hist.items()):
            last = pts[-1][1] if pts else None
            p.append(f"<tr><td>{E(job)}</td><td class='n'>{len(pts)}</td><td>{spark(pts) or DASH}</td>"
                     + _td(pct(last), _num(last)) + "</tr>")
        p.append("</tbody></table></div>")

    p.append("<footer>Not financial advice. Past results, even on held-out data, do not predict future returns."
             "</footer>")
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<meta name='color-scheme' content='light dark'><title>Backtest leaderboard</title>"
            f"<style>{CSS}</style></head><body>" + "".join(p) + f"<script>{JS}</script></body></html>")


# ---------------------------------------------------------------- main

def build(db: Path, batch: str, out: Path) -> tuple[str, str]:
    """(terminal text, html). Raises LabError for a missing or empty database."""
    jobs, runs = load(db)
    if batch not in ("latest", "all") and not any(j["batch"] == batch for j in jobs):
        raise LabError(f"no batch {batch!r} in {db}. Batches: "
                       + (", ".join(sorted({j['batch'] for j in jobs})[-5:]) or "none") + ".")
    if not jobs:
        raise LabError(f"{db} has no jobs yet. Run `bt run` first.")
    sel = select(jobs, batch)
    rows = table_rows(sel["runs"], runs)
    sweeps = sweep_tables(sel["sweeps"], runs)
    shown = sel["runs"] + sel["sweeps"]
    warnings = []
    m = mixed(shown, runs)
    if len(m["snapshot"]) > 1:
        warnings.append("These results come from different data snapshots (" + ", ".join(m["snapshot"])
                        + "), so they are not comparable. Rerun `bt run` on one snapshot.")
    if len(m["code"]) > 1:
        warnings.append("These results come from different code versions (" + ", ".join(m["code"])
                        + "), so they are not comparable. Rerun `bt run` on one version.")
    newest = max(shown, key=lambda j: (j["batch"], j["id"]), default=None) or max(jobs, key=lambda j: (j["batch"], j["id"]))
    head = {"snapshot": ", ".join(m["snapshot"]) or newest.get("snapshot") or "",
            "data_end": max((j.get("data_end") or "" for j in shown), default="") or newest.get("data_end") or "",
            "code": ", ".join(m["code"]) or newest.get("code") or "", "batch": newest["batch"]}
    hist = history(jobs, runs)
    if batch != "all":
        hist = {k: v for k, v in hist.items() if k in {r["job"] for r in rows}}
    scope = {"latest": "newest result per job", "all": "all batches"}.get(batch, f"batch {batch}")
    bench = bench_row(rows)
    return (text(rows, bench, sweeps, sel["failed"], warnings),
            page(rows, bench, sweeps, sel["failed"], hist, warnings, head, out.parent, scope))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="radar_backtest.leaderboard", description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", default=str(DEFAULT_DB), help="results database (default data/lab.db)")
    ap.add_argument("--batch", default="latest", help='"latest" (default), "all", or a batch time')
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="HTML page to write")
    ap.add_argument("--open", action="store_true", help="open the page in a browser")
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    try:
        term, page_ = build(Path(a.db), a.batch, out)
    except LabError as err:
        print(err, file=sys.stderr)
        return 1
    print(term)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page_, encoding="utf-8")
    print(f"\nWrote {out}")
    if a.open:
        webbrowser.open(out.as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
