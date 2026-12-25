"""radar_backtest.suite: registry, sweep grids, the parallel runner, lab.db and
the market cache, on the made-up fixture market. The fixture has no tw_margin,
tw_valuations or tw_foreign_holdings tables, so the strategies that read them
fail there, which is what the failure tests use."""

import dataclasses
import json
import multiprocessing
import os
import signal
import sqlite3
import sys
import time
import types

import pandas as pd
import pytest

from radar_backtest import config, data, runner, suite

from . import fixture


@pytest.fixture
def db(tmp_path):
    return fixture.build(tmp_path / "radar.db")


@pytest.fixture
def settings(db):
    return fixture.settings(db)


@pytest.fixture(scope="module")
def real():
    """radar.toml's own settings: registry tests need no data."""
    return config.load(fixture.REPO / "radar.toml")


def run_cli(*argv):
    return suite.main(list(argv))


def design(res):
    return next(p["summary"] for p in res.data["periods"] if p["period"] == "design")


# --- registry ----------------------------------------------------------------

def test_registry_knows_each_way_to_launch(real):
    jobs = suite.discover(real)
    kinds = {n: j.kind for n, j in jobs.items()}
    assert kinds["buy_and_hold"] == kinds["revenue_momentum"] == kinds["cycle_bottom"] == "weights"
    assert kinds["revenue_momentum:trust"] == "weights"
    assert dict(jobs["revenue_momentum:trust"].patch) == {"trust_filter": True}
    for name in ("breakout", "cheap_momentum", "foreign_climb", "near_high", "pullback",
                 "record_revenue", "revenue_surprise", "short_squeeze", "window_dressing"):
        assert kinds[name] == "orders", name
    assert {"dca:martingale", "dca:capped", "dca:martingale_trend"} <= set(kinds)
    assert kinds["dca:capped"] == "dca"
    assert kinds["foreign_flow:flow20"] == "flow"
    assert "swing" not in jobs and "dca" not in jobs and "foreign_flow" not in jobs


def test_a_new_strategy_file_shows_up(real, monkeypatch):
    class Fake:
        params = {"n": 3}

        def orders(self, view, book):
            return []

    mod = types.ModuleType("strategies.zz_new")
    mod.make = lambda params, settings: Fake()
    monkeypatch.setitem(sys.modules, "strategies.zz_new", mod)
    real_iter = suite.pkgutil.iter_modules
    monkeypatch.setattr(suite.pkgutil, "iter_modules",
                        lambda paths: [*real_iter(paths), types.SimpleNamespace(name="zz_new")])
    with_table = dataclasses.replace(real, strategies={**real.strategies, "zz_new": {"n": 3}})
    assert suite.discover(with_table)["zz_new"].kind == "orders"
    assert "zz_new" not in suite.discover(real)  # no [strategy.zz_new] table: not a strategy


def test_select_by_name_and_family(real):
    jobs = suite.discover(real)
    assert [j.name for j in suite.select(jobs, ["dca"])] == ["dca:martingale", "dca:capped", "dca:martingale_trend"]
    assert [j.name for j in suite.select(jobs, ["near_high", "dca:capped"])] == ["dca:capped", "near_high"]
    assert [j.name for j in suite.select(jobs, ["revenue_momentum"])] == ["revenue_momentum"]
    assert len(suite.select(jobs, [])) == len(jobs)


def test_unknown_name_lists_the_valid_ones(real):
    with pytest.raises(SystemExit) as err:
        suite.select(suite.discover(real), ["nope"])
    assert "near_high" in str(err.value) and "dca:capped" in str(err.value)


def test_list_loads_no_data(capsys, tmp_path):
    assert run_cli("run", "--list", "--db", str(tmp_path / "missing.db")) == 0
    out = capsys.readouterr().out
    assert "near_high" in out and "foreign_flow:flow20" in out and "revenue_momentum:trust" in out


# --- grids -------------------------------------------------------------------

def test_values_take_the_type_of_the_existing_param():
    assert suite.parse_value("12", 8) == 12 and isinstance(suite.parse_value("12", 8), int)
    assert suite.parse_value("5e6", 8) == 5_000_000 and isinstance(suite.parse_value("5e6", 8), int)
    assert suite.parse_value("1", 0.5) == 1.0 and isinstance(suite.parse_value("1", 0.5), float)
    assert suite.parse_value("0.15", 0.5) == 0.15
    assert suite.parse_value("false", True) is False and suite.parse_value("Yes", False) is True
    assert suite.parse_value("martingale", "flow") == "martingale"
    assert suite.parse_value("none", None) is None and suite.parse_value("0.1", None) == 0.1
    for text, current in (("2.5", 8), ("x", 8), ("x", 0.5), ("maybe", True)):
        with pytest.raises(ValueError):
            suite.parse_value(text, current)


def test_grid_parsing_and_product(real):
    job = suite.discover(real)["near_high"]
    valid = suite.sweep_keys(job, real)
    assert valid["max_positions"] == 10 and "revenue_weight" in valid
    grid = suite.parse_grid(["max_positions=5,10,5", "stop_loss=0.05,0.2"], valid)
    assert grid == {"max_positions": [5, 10], "stop_loss": [0.05, 0.2]}
    assert all(isinstance(v, int) for v in grid["max_positions"])
    assert suite.combos(grid) == [{"max_positions": 5, "stop_loss": 0.05}, {"max_positions": 5, "stop_loss": 0.2},
                                  {"max_positions": 10, "stop_loss": 0.05}, {"max_positions": 10, "stop_loss": 0.2}]


@pytest.mark.parametrize("spec", ["nope=1", "max_positions", "max_positions=", "max_positions=x"])
def test_bad_grid_is_an_error(real, spec):
    valid = suite.sweep_keys(suite.discover(real)["near_high"], real)
    with pytest.raises(SystemExit) as err:
        suite.parse_grid([spec], valid)
    if spec.startswith("nope"):
        assert "max_positions" in str(err.value) and "stop_loss" in str(err.value)


def test_sweep_keys_follow_the_variant(real):
    keys = suite.sweep_keys(suite.discover(real)["dca:capped"], real)
    assert keys["stop_loss"] == 0.20 and keys["max_adds"] == 3 and "stress_windows" not in keys
    assert "trust_filter" not in suite.sweep_keys(suite.discover(real)["revenue_momentum:trust"], real)


def test_overrides_go_into_a_copy_of_the_settings(real):
    jobs = suite.discover(real)
    s = suite.job_settings(jobs["dca:capped"], real, {"stop_loss": 0.3})
    assert s.strategies["dca"]["capped"]["stop_loss"] == 0.3
    assert real.strategies["dca"]["capped"]["stop_loss"] == 0.20
    s = suite.job_settings(jobs["revenue_momentum:trust"], real, {"top_n": 5})
    assert s.strategies["revenue_momentum"]["trust_filter"] is True and s.strategies["revenue_momentum"]["top_n"] == 5
    assert real.strategies["revenue_momentum"]["trust_filter"] is False


# --- ranking -----------------------------------------------------------------

def fake(label, d_sharpe, d_cagr, t_sharpe, t_cagr, overrides=None):
    def summ(sharpe, cagr):
        return {"sharpe": sharpe, "cagr": cagr, "max_drawdown": -0.1, "trades": 3}
    job = suite.Job("near_high", "near_high", "orders")
    periods = [{"period": "design", "summary": summ(d_sharpe, d_cagr), "bench_summary": {}, "benchmark": "0050"},
               {"period": "test", "summary": summ(t_sharpe, t_cagr), "bench_summary": {}, "benchmark": "0050"}]
    return suite.Result(suite.Task(job, overrides or {"x": label}, label), True, 1.0, "t", data={"periods": periods})


def test_sweep_ranks_by_design_only():
    a = fake("a", 1.0, 0.10, 9.0, 0.90)      # best on test by far
    b = fake("b", 1.5, 0.05, -1.0, -0.5)     # best design Sharpe
    c = fake("c", 1.5, 0.08, 0.0, 0.0)       # ties b on Sharpe, more CAGR
    d = suite.Result(suite.Task(a.task.job, {"x": "d"}, "d"), False, 1.0, "t", error="boom")
    e = fake("e", None, 0.2, 5.0, 5.0)       # no Sharpe: behind every number
    assert [r.task.label for r in suite.rank_design([a, b, c, d, e])] == ["c", "b", "a", "e", "d"]
    flipped = [fake(r.task.label, *v) for r, v in zip((a, b, c), ((1.0, 0.10, -9, -9), (1.5, 0.05, 9, 9), (1.5, 0.08, 9, 9)))]
    assert [r.task.label for r in suite.rank_design(flipped)] == ["c", "b", "a"]


# --- running -----------------------------------------------------------------

def tasks(*names, settings):
    jobs = suite.discover(settings)
    return [suite.Task(jobs[n]) for n in names]


def test_parallel_results_equal_the_direct_run(db, settings):
    md = data.load(db)
    from strategies import near_high, swing
    out = suite.run_batch(tasks("buy_and_hold", "near_high", "dca:capped", "revenue_momentum", settings=settings),
                          md, settings, jobs=2)
    by = {r.task.name: r for r in out}
    assert all(r.ok for r in out), [r.error for r in out]
    direct = {
        "buy_and_hold": runner.run(md, settings, runner.strategy_factory("buy_and_hold", settings),
                                   report_dir=None, save=False),
        "near_high": swing.run(md, settings, near_high.make, "near_high", report_dir=None, save=False),
        "revenue_momentum": runner.run(md, settings, runner.strategy_factory("revenue_momentum", settings),
                                       report_dir=None, save=False),
    }
    from strategies import dca
    direct["dca:capped"] = dca.run_variant(md, settings, "capped", report_dir=None, save=False)
    for name, want in direct.items():
        got = by[name].data
        assert got["strategy"] == want["strategy"] and got["params"] == want["params"]
        assert [(p["period"], p["summary"], p["bench_summary"]) for p in got["periods"]] == \
               [(p["period"], p["summary"], p["bench_summary"]) for p in want["periods"]]
    assert by["near_high"].data["strategy"] == "near_high"


def test_workers_send_back_plain_data(db, settings):
    out = suite.run_batch(tasks("buy_and_hold", settings=settings), data.load(db), settings, jobs=1)
    assert set(out[0].data) == {"strategy", "params", "snapshot", "code", "reports", "periods"}
    assert not any(isinstance(v, pd.DataFrame | pd.Series) for p in out[0].data["periods"] for v in p.values())


def test_a_failing_job_does_not_stop_the_others(db, settings):
    names = ("cheap_momentum", "buy_and_hold", "short_squeeze", "revenue_momentum")
    seen = []
    out = suite.run_batch(tasks(*names, settings=settings), data.load(db), settings, jobs=2, on_done=seen.append)
    by = {r.task.name: r for r in out}
    assert len(seen) == 4
    assert not by["cheap_momentum"].ok and "tw_valuations" in by["cheap_momentum"].error
    assert not by["short_squeeze"].ok
    assert by["buy_and_hold"].ok and by["revenue_momentum"].ok


def test_a_killed_job_is_a_failure_not_a_crash(db, settings, monkeypatch):
    real_execute = suite.execute

    def execute(task, *a):
        if task.job.name == "near_high":
            os.kill(os.getpid(), signal.SIGKILL)  # what the OOM killer does
        return real_execute(task, *a)

    monkeypatch.setattr(suite, "execute", execute)
    out = suite.run_batch(tasks("near_high", "buy_and_hold", settings=settings), data.load(db), settings, jobs=2)
    by = {r.task.name: r for r in out}
    assert not by["near_high"].ok and "signal 9" in by["near_high"].error
    assert by["buy_and_hold"].ok


def test_ctrl_c_stops_the_workers(db, settings, monkeypatch):
    def interrupt(res):
        raise KeyboardInterrupt

    quick = suite.Task(suite.Job("quick", "buy_and_hold", "weights"))
    slow = [suite.Task(suite.Job(f"slow{i}", "buy_and_hold", "weights")) for i in range(2)]
    monkeypatch.setattr(suite, "execute", lambda t, *a: (_ for _ in ()).throw(RuntimeError("x"))
                        if t.job.name == "quick" else time.sleep(60))
    t0 = time.monotonic()
    with pytest.raises(suite.Interrupted) as err:
        suite.run_batch([quick, *slow], data.load(db), settings, jobs=3, on_done=interrupt)
    assert time.monotonic() - t0 < 30
    assert len(err.value.stopped) == 2
    assert multiprocessing.active_children() == []


def test_memory_gate_waits_but_always_allows_one(db, settings, monkeypatch):
    """With no memory to spare, jobs still run, one after the other."""
    monkeypatch.setattr(suite, "mem_available_mb", lambda: 100.0)
    out = suite.run_batch(tasks("buy_and_hold", "revenue_momentum", "cycle_bottom", settings=settings),
                          data.load(db), settings, jobs=3)
    assert all(r.ok for r in out)
    assert len(out) == 3


# --- lab.db ------------------------------------------------------------------

def test_run_writes_lab_db_and_leaves_radar_db_alone(db, tmp_path, capsys):
    before = db.read_bytes()
    code = run_cli("run", "buy_and_hold", "revenue_momentum", "cheap_momentum", "--db", str(db),
                   "--no-reports", "--jobs", "2")
    assert code == 1  # cheap_momentum failed on the fixture
    out = capsys.readouterr().out
    assert "FAILED" in out and "buy_and_hold" in out and "sum of job times" in out
    assert db.read_bytes() == before
    lab = tmp_path / "lab.db"
    assert lab.exists()
    con = sqlite3.connect(lab)
    rows = {r[0]: r for r in con.execute(
        "SELECT job, batch, kind, strategy, overrides, status, error, seconds, run_at, snapshot, code, data_end, run_ids"
        " FROM lab_jobs")}
    assert set(rows) == {"buy_and_hold", "revenue_momentum", "cheap_momentum"}
    ok, bad = rows["buy_and_hold"], rows["cheap_momentum"]
    assert ok[2:6] == ("run", "buy_and_hold", "{}", "ok") and ok[6] == "" and ok[7] > 0
    assert len(ok[1]) == 19 and ok[1] == bad[1]  # one batch, "YYYY-MM-DD HH:MM:SS"
    assert ok[9] == "unversioned" and ok[11] == "2020-03-31"
    assert bad[5] == "failed" and "tw_valuations" in bad[6] and json.loads(bad[12]) == []
    ids = json.loads(ok[12])
    assert len(ids) == 2
    runs = con.execute(f"SELECT strategy, period, run_at FROM backtest_runs WHERE id IN ({','.join('?' * 2)}) ORDER BY id",
                       ids).fetchall()
    assert [(s, p) for s, p, _ in runs] == [("buy_and_hold_0050", "design"), ("buy_and_hold_0050", "test")]
    assert runs[0][2] == ok[8]
    all_ids = [i for r in rows.values() for i in json.loads(r[12])]
    assert len(all_ids) == len(set(all_ids)) == con.execute("SELECT COUNT(*) FROM backtest_runs").fetchone()[0]
    assert "lab_jobs" not in {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM sqlite_master")}
    assert "backtest_runs" not in {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM sqlite_master")}


def test_no_save_writes_nothing_and_reports_can_be_skipped(db, tmp_path):
    assert run_cli("run", "buy_and_hold", "--db", str(db), "--no-save", "--no-reports") == 0
    assert not (tmp_path / "lab.db").exists()


def test_two_suite_runs_cannot_overlap(tmp_path):
    lock = tmp_path / "lab.lock"
    with suite.lab_lock(lock):
        with pytest.raises(SystemExit) as err:
            with suite.lab_lock(lock):
                pass
        assert "another suite run" in str(err.value)
    with suite.lab_lock(lock):  # free again
        pass


# --- sweep -------------------------------------------------------------------

def test_sweep_end_to_end(db, tmp_path, capsys):
    toml = fixture.REPO / "radar.toml"
    toml_before = toml.read_bytes()
    code = run_cli("sweep", "near_high", "--db", str(db), "--grid", "max_positions=5,10",
                   "--grid", "stop_loss=0.05,0.2", "--jobs", "2")
    assert code == 0
    out = capsys.readouterr().out
    assert "overfitting" in out and "design Sharpe" in out and "test Sharpe" in out
    assert toml.read_bytes() == toml_before
    con = sqlite3.connect(tmp_path / "lab.db")
    rows = con.execute("SELECT job, kind, strategy, overrides, status FROM lab_jobs ORDER BY id").fetchall()
    assert len(rows) == 1 + 4  # current plus the four combinations (none of them equals current)
    assert ("near_high [current]", "sweep", "near_high", "{}", "ok") in rows


def test_sweep_has_current_job_and_skips_its_twin(db, tmp_path, capsys):
    # max_positions=10 is the current value, so that combination is the current job.
    assert run_cli("sweep", "near_high", "--db", str(db), "--grid", "max_positions=5,10", "--jobs", "2") == 0
    rows = sqlite3.connect(tmp_path / "lab.db").execute("SELECT job, overrides FROM lab_jobs ORDER BY id").fetchall()
    assert sorted(r[0] for r in rows) == ["near_high [current]", "near_high [max_positions=5]"]
    assert "current *" in capsys.readouterr().out


def test_sweep_refuses_too_many_and_unknown_keys(db, tmp_path):
    with pytest.raises(SystemExit) as err:
        run_cli("sweep", "near_high", "--db", str(db), "--grid", "max_positions=1,2,3", "--grid",
                "stop_loss=0.1,0.2", "--max", "5")
    assert "6 combinations" in str(err.value)
    with pytest.raises(SystemExit) as err:
        run_cli("sweep", "near_high", "--db", str(db), "--grid", "bogus=1")
    assert "stop_loss" in str(err.value)
    with pytest.raises(SystemExit) as err:
        run_cli("sweep", "dca", "--db", str(db), "--grid", "stop_loss=0.1")
    assert "dca:capped" in str(err.value)
    assert not (tmp_path / "lab.db").exists()


# --- market cache ------------------------------------------------------------

def cached_files(db):
    return sorted((db.parent / "cache").glob("marketdata-*.pkl"))


def test_cache_miss_then_hit(db, settings):
    md, how = suite.load_market(settings)
    assert how == "db" and len(cached_files(db)) == 1
    again, how = suite.load_market(settings)
    assert how == "cache" and again.db_path == db
    pd.testing.assert_frame_equal(again.adj_close, md.adj_close)
    pd.testing.assert_frame_equal(again.revenue, md.revenue)
    pd.testing.assert_frame_equal(again.companies, md.companies)
    assert not list((db.parent / "cache").glob(".*tmp"))


def test_cache_follows_the_database_and_min_coverage(db, settings):
    suite.load_market(settings)
    first = cached_files(db)
    con = sqlite3.connect(db)
    con.execute("UPDATE companies SET name = 'Renamed' WHERE ticker = '2222'")
    con.commit()
    con.close()
    md, how = suite.load_market(settings)
    assert how == "db" and "Renamed" in set(md.companies["name"])
    second = cached_files(db)
    assert len(second) == 1 and second != first  # only the newest is kept
    assert suite.load_market(dataclasses.replace(settings, min_coverage=0.5))[1] == "db"
    assert suite.load_market(settings)[1] == "db"  # that replaced the file again
    assert len(cached_files(db)) == 1


def test_cache_key_sees_the_wal_file(db):
    k = suite.cache_key(db, 0.9)
    db.with_name(db.name + "-wal").write_bytes(b"x")
    assert suite.cache_key(db, 0.9) != k


def test_cache_key_sees_the_loader_code(db, monkeypatch, tmp_path):
    k = suite.cache_key(db, 0.9)
    fake_data = tmp_path / "data.py"
    fake_data.write_text(open(data.__file__).read() + "\n# changed\n")
    monkeypatch.setattr(suite.data, "__file__", str(fake_data))
    assert suite.cache_key(db, 0.9) != k


def test_corrupt_cache_is_ignored_and_rebuilt(db, settings):
    suite.load_market(settings)
    path = cached_files(db)[0]
    for damage in (path.read_bytes()[:200], b"not a pickle", b""):
        path.write_bytes(damage)
        md, how = suite.load_market(settings)
        assert how == "db" and md.close.shape[1] == 3
        assert suite.load_market(settings)[1] == "cache"  # healed


def test_wrong_object_in_the_cache_is_ignored(db, settings):
    import pickle
    suite.load_market(settings)
    path = cached_files(db)[0]
    key = path.stem.removeprefix("marketdata-")
    with path.open("wb") as f:
        pickle.dump(key, f)
        pickle.dump({"not": "market data"}, f)
    assert suite.load_market(settings)[1] == "db"
