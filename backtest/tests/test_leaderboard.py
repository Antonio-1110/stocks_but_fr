"""The leaderboard page and table, on a synthetic lab.db in a temp dir."""

from __future__ import annotations

import json
import sqlite3

import pytest

from radar_backtest import leaderboard, results

JOBS_SQL = """CREATE TABLE lab_jobs (id INTEGER PRIMARY KEY, batch TEXT, kind TEXT, job TEXT,
strategy TEXT, overrides TEXT, status TEXT, error TEXT, seconds REAL, run_at TEXT,
snapshot TEXT, code TEXT, data_end TEXT, run_ids TEXT)"""


def summary(cagr, sharpe=1.0, bench=0.10, **kw):
    s = {"start": "2012-01-02", "end": "2019-12-31", "total_return": 1.0, "cagr": cagr,
         "max_drawdown": -0.2, "sharpe": sharpe, "trades": 40, "win_rate": 0.55,
         "worst_trade_pct": -0.1, "worst_trade_ticker": "2330", "peak_deployed": 1e6,
         "longest_underwater_days": 30, "longest_underwater_ticker": "2330",
         "annual_turnover": 2.5, "total_costs": 1000.0, "initial_capital": 1e6, "final_equity": 2e6,
         "excess_cagr": None if cagr is None else cagr - bench}
    s.update(kw)
    return s


BENCH = {"total_return": 1.0, "cagr": 0.10, "max_drawdown": -0.3, "sharpe": 0.6}


class Lab:
    def __init__(self, path):
        self.path = path
        self.n = 0
        con = sqlite3.connect(path)
        con.execute(JOBS_SQL)
        con.commit()
        con.close()

    def add(self, batch, job, design=None, test=None, kind="run", overrides=None, status="ok",
            error=None, snapshot="snapA", code="abc123", strategy=None, report=""):
        strategy = strategy or job
        ids = []
        periods = [{"period": p, "summary": s, "bench_summary": BENCH, "benchmark": "0050"}
                   for p, s in (("design", design), ("test", test)) if s is not None]
        if periods and status == "ok":
            results.save(self.path, batch, strategy, {}, periods, report, snapshot=snapshot, code=code)
            con = sqlite3.connect(self.path)
            ids = [r[0] for r in con.execute("SELECT id FROM backtest_runs ORDER BY id DESC LIMIT ?", (len(periods),))]
            con.close()
        con = sqlite3.connect(self.path)
        con.execute("INSERT INTO lab_jobs (batch, kind, job, strategy, overrides, status, error, seconds, run_at,"
                    " snapshot, code, data_end, run_ids) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (batch, kind, job, strategy, json.dumps(overrides or {}), status, error, 1.0, batch,
                     snapshot, code, "2026-10-08", json.dumps(ids)))
        con.commit()
        con.close()


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path / "lab.db")


def render(lab, batch="latest", tmp_path=None):
    out = lab.path.parent / "reports" / "index.html"
    term, page = leaderboard.build(lab.path, batch, out)
    return term, page


def test_missing_db_exits_1(tmp_path, capsys):
    rc = leaderboard.main(["--db", str(tmp_path / "none.db"), "--out", str(tmp_path / "o.html")])
    assert rc == 1
    assert "bt run" in capsys.readouterr().err
    assert not (tmp_path / "o.html").exists()


def test_sorted_by_test_excess_and_flag(lab):
    lab.add("2026-10-01 10:00:00", "good", summary(0.15), summary(0.20))
    lab.add("2026-10-01 10:00:00", "overfit", summary(0.30), summary(0.05))
    lab.add("2026-10-01 10:00:00", "meh", summary(0.12), summary(0.12))
    rows = leaderboard.table_rows(leaderboard.select(leaderboard.load(lab.path)[0], "latest")["runs"],
                                  leaderboard.load(lab.path)[1])
    assert [r["job"] for r in rows] == ["good", "meh", "overfit"]
    assert [r["flag"] for r in rows] == [False, False, True]
    term, page = render(lab)
    assert "overfit !" in term and "beat 0050 in design but not in test" in term
    assert "0050 (benchmark)" in page and "Not financial advice." in page
    assert "<script src" not in page and "http://" not in page and "https://" not in page


def test_newest_result_per_job_and_history(lab):
    lab.add("2026-10-01 10:00:00", "a", summary(0.10), summary(0.12))
    lab.add("2026-10-02 10:00:00", "a", summary(0.10), summary(0.18))
    lab.add("2026-10-03 10:00:00", "a", summary(0.10), summary(0.16))
    jobs, runs = leaderboard.load(lab.path)
    rows = leaderboard.table_rows(leaderboard.select(jobs, "latest")["runs"], runs)
    assert len(rows) == 1 and rows[0]["test"]["cagr"] == 0.16
    assert len(leaderboard.table_rows(leaderboard.select(jobs, "all")["runs"], runs)) == 3
    one = leaderboard.table_rows(leaderboard.select(jobs, "2026-10-02 10:00:00")["runs"], runs)
    assert one[0]["test"]["cagr"] == 0.18
    _, page = render(lab)
    assert "<svg" in page  # sparkline from three batches


def test_null_metrics_and_single_period(lab):
    lab.add("2026-10-01 10:00:00", "nulls", summary(None, sharpe=None, win_rate=None, trades=None),
            summary(None, sharpe=None))
    lab.add("2026-10-01 10:00:00", "design_only", summary(0.2), None)
    term, page = render(lab)
    body = page.split("<body>")[1].split("<script>")[0]
    assert "nulls" in body and "design_only" in body
    assert "None" not in body and "nan" not in body.lower().replace("financial", "")
    assert "design_only" in term


def test_only_failed_jobs(lab):
    lab.add("2026-10-01 10:00:00", "broken", status="failed", error="Traceback\nValueError: no price data")
    term, page = render(lab)
    assert "No successful run jobs" in page
    assert "ValueError: no price data" in page and "Failed jobs" in page
    assert "FAILED run broken" in term


def test_failure_hidden_once_a_newer_run_succeeded(lab):
    lab.add("2026-10-01 10:00:00", "j", status="failed", error="boom")
    lab.add("2026-10-02 10:00:00", "j", summary(0.2), summary(0.2))
    _, page = render(lab)
    assert "Failed jobs" not in page


def test_html_escaping(lab):
    evil = "<script>alert(1)</script>"
    lab.add("2026-10-01 10:00:00", evil, summary(0.2), summary(0.2))
    lab.add("2026-10-01 10:00:00", "bad", status="failed", error=f"x {evil} & y")
    lab.add("2026-10-01 10:00:00", "s", summary(0.2, 1.0), summary(0.2), kind="sweep",
            overrides={"k": evil}, strategy="s")
    _, page = render(lab)
    assert evil not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_sweep_ranked_by_design_sharpe_only(lab):
    b = "2026-10-01 10:00:00"
    lab.add(b, "s1", summary(0.1, sharpe=1.0), summary(0.0, sharpe=-1.0), kind="sweep", overrides={}, strategy="s")
    lab.add(b, "s2", summary(0.1, sharpe=1.5), summary(0.0, sharpe=-3.0), kind="sweep", overrides={"n": 5}, strategy="s")
    lab.add(b, "s3", summary(0.1, sharpe=0.5), summary(0.9, sharpe=9.0), kind="sweep", overrides={"n": 9}, strategy="s")
    jobs, runs = leaderboard.load(lab.path)
    (table,) = leaderboard.sweep_tables(leaderboard.select(jobs, "latest")["sweeps"], runs)
    assert [r["job"] for r in table["rows"]] == ["s2", "s1", "s3"]  # s3 has the best test and ranks last
    assert [r["current"] for r in table["rows"]] == [False, True, False]
    term, page = render(lab)
    assert "class=hl" in page and "overfitting" in page
    assert "s2" not in page.split("<h2>Strategies</h2>")[1].split("<h2>Sweeps")[0]  # sweeps are not leaderboard rows


def test_mixed_snapshot_and_code_warning(lab):
    lab.add("2026-10-01 10:00:00", "a", summary(0.2), summary(0.2), snapshot="snapA", code="c1")
    lab.add("2026-10-01 10:00:00", "b", summary(0.2), summary(0.2), snapshot="snapB", code="c2")
    term, page = render(lab)
    assert "different data snapshots" in page and "different code versions" in page
    assert "WARNING" in term


def test_single_snapshot_has_no_warning(lab):
    lab.add("2026-10-01 10:00:00", "a", summary(0.2), summary(0.2))
    lab.add("2026-10-01 10:00:00", "b", summary(0.2), summary(0.2))
    _, page = render(lab)
    assert 'role="alert"' not in page
    assert "snapA" in page and "2026-10-08" in page and "abc123" in page


def test_report_link_only_if_file_exists(lab, tmp_path):
    rep = lab.path.parent / "reports" / "a-run.md"
    rep.parent.mkdir()
    rep.with_suffix(".html").write_text("x")
    lab.add("2026-10-01 10:00:00", "a", summary(0.2), summary(0.2), report=str(rep))
    lab.add("2026-10-01 10:00:00", "b", summary(0.2), summary(0.2), report=str(rep.with_name("gone.md")))
    _, page = render(lab)
    assert 'href="a-run.html"' in page and page.count("href=") == 1


def test_main_writes_page_read_only(lab, tmp_path, capsys):
    lab.add("2026-10-01 10:00:00", "a", summary(0.2), summary(0.2))
    before = lab.path.read_bytes()
    out = tmp_path / "x" / "index.html"
    assert leaderboard.main(["--db", str(lab.path), "--out", str(out)]) == 0
    assert out.read_text().startswith("<!doctype html>")
    assert lab.path.read_bytes() == before
    assert leaderboard.main(["--db", str(lab.path), "--out", str(out), "--batch", "1999-01-01 00:00:00"]) == 1
