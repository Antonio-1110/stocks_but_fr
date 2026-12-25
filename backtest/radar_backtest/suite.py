"""Run every strategy and variant, or a parameter sweep, in parallel (local lab).

    python -m radar_backtest.suite run [NAMES...] [--jobs N] [--list] [--db PATH]
    python -m radar_backtest.suite sweep STRATEGY --grid key=v1,v2 [--grid ...]

`run` does what `python -m radar_backtest <name>` and each strategy's own main()
do, for all of them at once, over the design and the test period. `sweep`
tries the cartesian product of parameter overrides on one strategy, always
with the current radar.toml settings as a "current" job, and ranks by the
design period only. radar.toml is never written.

How it runs, because the machine is also a server:

- The market is loaded once in this process (or unpickled from data/cache/),
  then every job runs in its own forked process that shares it copy-on-write.
  One job per process: strategies patch runner.Engine and keep per-process
  caches, and the memory goes back to the system when the job ends.
- Everything runs at nice 10 and with oom_score_adj 1000, so the kernel
  kills a backtest before it touches a service. One BLAS thread per process.
- A new job starts only if MemAvailable stays above a 2 GB reserve once it
  has grown to its estimated size (one job is always allowed). The estimate
  starts at EST_JOB_MB and follows the biggest job seen so far.
- Workers return summaries only. This process alone writes, to lab.db next to
  the market database (never radar.db, which every sync replaces): the
  backtest_runs rows, through results.save, and one lab_jobs row per job.
  data/lab.lock stops two suite runs at once.
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"  # before numpy is imported: workers are the parallelism

import argparse  # noqa: E402
import contextlib  # noqa: E402
import copy  # noqa: E402
import dataclasses  # noqa: E402
import datetime as dt  # noqa: E402
import fcntl  # noqa: E402
import gc  # noqa: E402
import hashlib  # noqa: E402
import importlib  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402
import multiprocessing  # noqa: E402
import multiprocessing.connection  # noqa: E402
import pickle  # noqa: E402
import pkgutil  # noqa: E402
import signal  # noqa: E402
import sqlite3  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402
from collections import deque  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from pathlib import Path  # noqa: E402

import pandas as pd  # noqa: E402

from . import config, data, results, runner  # noqa: E402
from .config import Settings  # noqa: E402
from .data import MarketData  # noqa: E402

BACKTEST_DIR = runner.BACKTEST_DIR
if str(BACKTEST_DIR) not in sys.path:
    sys.path.insert(0, str(BACKTEST_DIR))

RESERVE_MB = 2048      # MemAvailable the machine keeps for its services
EST_JOB_MB = 800       # first guess of what one job grows by; the biggest seen replaces it
CPU_SPARE = 2          # threads left for everything else
NOT_STRATEGIES = {"swing"}

# [strategy.<name>] parameters that turn one strategy into more jobs: a job
# `name:variant` is the base table plus these.
EXTRA_VARIANTS = {"revenue_momentum": {"trust": {"trust_filter": True}}}

LAB_SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_jobs (
	id        INTEGER PRIMARY KEY AUTOINCREMENT,
	batch     TEXT NOT NULL,                -- start of the suite run, YYYY-MM-DD HH:MM:SS
	kind      TEXT NOT NULL,                -- 'run' or 'sweep'
	job       TEXT NOT NULL,
	strategy  TEXT NOT NULL,
	overrides TEXT NOT NULL DEFAULT '{}',   -- json, {} for the current settings
	status    TEXT NOT NULL,                -- 'ok' or 'failed'
	error     TEXT NOT NULL DEFAULT '',
	seconds   REAL,
	run_at    TEXT NOT NULL,                -- job start; the run_at of its backtest_runs rows
	snapshot  TEXT,
	code      TEXT,
	data_end  TEXT,
	run_ids   TEXT NOT NULL DEFAULT '[]'    -- json list of backtest_runs.id this job wrote
);
"""


# --- registry ----------------------------------------------------------------

@dataclass(frozen=True)
class Job:
    """One thing `run` can run. kind says how it launches:
    weights  runner.run with strategy_factory (target weights);
    orders   strategies.swing.run (order based);
    dca      strategies.dca.run_variant;
    flow     runner.run with foreign_flow.build;
    broken   a strategies file that did not import (the job fails with why)."""

    name: str
    family: str                  # strategies/<family>.py, or buy_and_hold
    kind: str
    variant: str | None = None
    patch: tuple = ()            # (key, value) pairs added to the family's table
    error: str = ""


def _module(family: str):
    return importlib.import_module(f"strategies.{family}")


def discover(settings: Settings) -> dict[str, Job]:
    """Every job, by name. A file in strategies/ with make() and a
    [strategy.<name>] table shows up; its launch kind comes from what it has
    (variants of dca and foreign_flow) or what make() returns (`orders`)."""
    jobs = {"buy_and_hold": Job("buy_and_hold", "buy_and_hold", "weights")}
    names = sorted(m.name for m in pkgutil.iter_modules([str(BACKTEST_DIR / "strategies")])
                   if not m.name.startswith("_") and m.name not in NOT_STRATEGIES)
    for fam in names:
        table = settings.strategies.get(fam)
        if table is None:
            continue
        try:
            mod = _module(fam)
            if hasattr(mod, "run_variant") and hasattr(mod, "variants"):
                for v in mod.variants(table):
                    jobs[f"{fam}:{v}"] = Job(f"{fam}:{v}", fam, "dca", v)
            elif hasattr(mod, "variants") and hasattr(mod, "build"):
                for v in mod.variants(settings):
                    jobs[f"{fam}:{v}"] = Job(f"{fam}:{v}", fam, "flow", v)
            elif hasattr(mod, "make"):
                obj = mod.make(table, settings)
                kind = "orders" if callable(getattr(obj, "orders", None)) else "weights"
                jobs[fam] = Job(fam, fam, kind)
                for v, patch in EXTRA_VARIANTS.get(fam, {}).items():
                    jobs[f"{fam}:{v}"] = Job(f"{fam}:{v}", fam, kind, v, tuple(patch.items()))
        except Exception as err:  # noqa: BLE001 - listed, and fails when run
            jobs[fam] = Job(fam, fam, "broken", error=f"{type(err).__name__}: {err}")
    return jobs


def select(jobs: dict[str, Job], names: list[str]) -> list[Job]:
    """The jobs named, in registry order. A job's own name wins; otherwise a
    bare family name (`dca`) means all its `family:variant` jobs."""
    if not names:
        return list(jobs.values())
    picked: dict[str, Job] = {}
    for n in names:
        if n in jobs:
            picked[n] = jobs[n]
            continue
        group = {k: j for k, j in jobs.items() if j.family == n and j.variant}
        if not group:
            raise SystemExit(f"unknown job {n!r}. Valid names:\n  " + "\n  ".join(jobs))
        picked.update(group)
    return [j for k, j in jobs.items() if k in picked]


def job_settings(job: Job, settings: Settings, overrides: dict | None = None) -> Settings:
    """`settings` with this job's variant patch and the overrides written into
    its strategy table (a copy: radar.toml and the caller's settings are not touched)."""
    strategies = copy.deepcopy(settings.strategies)
    table = strategies.setdefault(job.family, {})
    if job.kind in ("dca", "flow"):
        table = table.setdefault(job.variant, {})
    else:
        table.update(dict(job.patch))
    table.update(overrides or {})
    return dataclasses.replace(settings, strategies=strategies)


def build_strategy(job: Job, settings: Settings):
    """The strategy object for `settings`, no data needed (its .params are the
    effective ones, defaults included). None for buy_and_hold."""
    if job.family == "buy_and_hold":
        return None
    mod, table = _module(job.family), settings.strategies.get(job.family, {})
    if job.kind == "dca":
        return mod.make(table, settings, job.variant)
    if job.kind == "flow":
        return mod.build(job.variant, mod.variants(settings)[job.variant])
    return mod.make(table, settings)


# --- sweep grids -------------------------------------------------------------

_TRUE, _FALSE = {"true", "yes", "1", "on"}, {"false", "no", "0", "off"}


def parse_value(text: str, current):
    """`text` as the type of the existing parameter. An int accepts 5e6 too;
    a parameter that is None now (unset) takes null/none, a number, or text."""
    text = text.strip()
    if isinstance(current, bool):
        if text.lower() in _TRUE:
            return True
        if text.lower() in _FALSE:
            return False
        raise ValueError(f"{text!r} is not a bool (true/false)")
    if isinstance(current, int):
        try:
            return int(text)
        except ValueError:
            pass
        try:
            f = float(text)
        except ValueError:
            raise ValueError(f"{text!r} is not an int") from None
        if f != int(f):
            raise ValueError(f"{text!r} is not an int")
        return int(f)
    if isinstance(current, float):
        try:
            return float(text)
        except ValueError:
            raise ValueError(f"{text!r} is not a number") from None
    if current is None:
        if text.lower() in ("none", "null"):
            return None
        for conv in (int, float):
            try:
                return conv(text)
            except ValueError:
                pass
    return text


def sweep_keys(job: Job, settings: Settings) -> dict:
    """Parameters a sweep may override: scalar ones of the effective params,
    except what the variant itself fixes."""
    strat = build_strategy(job, settings)
    if strat is None:
        raise SystemExit(f"{job.name} has no parameters to sweep")
    fixed = {k for k, _ in job.patch}
    return {k: v for k, v in strat.params.items()
            if not isinstance(v, (dict, list, tuple)) and k not in fixed}


def parse_grid(specs: list[str], valid: dict) -> dict[str, list]:
    """['top_n=8,12', ...] -> {'top_n': [8, 12]}. Errors name the valid keys."""
    grid: dict[str, list] = {}
    for spec in specs:
        key, eq, raw = spec.partition("=")
        key = key.strip()
        if not eq or not raw.strip():
            raise SystemExit(f"--grid {spec!r}: expected key=v1,v2,...")
        if key not in valid:
            raise SystemExit(f"unknown parameter {key!r}. Valid keys:\n  " + "\n  ".join(
                f"{k} ({type(v).__name__ if v is not None else 'unset'}, now {v!r})" for k, v in valid.items()))
        if key in grid:
            raise SystemExit(f"--grid {key} given twice")
        try:
            values = [parse_value(v, valid[key]) for v in raw.split(",")]
        except ValueError as err:
            raise SystemExit(f"--grid {key}: {err}") from None
        grid[key] = list(dict.fromkeys(values))
    return grid


def combos(grid: dict[str, list]) -> list[dict]:
    keys = list(grid)
    return [dict(zip(keys, vals)) for vals in itertools.product(*grid.values())]


def label_of(overrides: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in overrides.items()) or "current"


# --- the market, cached ------------------------------------------------------

def _stat(path: Path) -> tuple:
    try:
        st = path.stat()
        return (st.st_size, st.st_mtime_ns)
    except FileNotFoundError:
        return (0, 0)


def cache_key(db_path: Path, min_coverage: float) -> str:
    """Changes with the database (a collector writing in WAL mode moves the
    -wal file, not the main one), min_coverage, data.py's source and pandas."""
    db_path = Path(db_path).resolve()
    code = hashlib.sha256(Path(data.__file__).read_bytes()).hexdigest()
    parts = [str(db_path), *_stat(db_path), *_stat(db_path.with_name(db_path.name + "-wal")),
             repr(float(min_coverage)), code, pd.__version__]
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:20]


def _cache_dir(db_path: Path) -> Path:
    return Path(db_path).parent / "cache"


def load_market(settings: Settings, use_cache: bool = True) -> tuple[MarketData, str]:
    """data.load(settings.db_path, settings.min_coverage), through a pickle in
    cache/ next to the database. Returns (data, "cache" | "db"). Only the
    newest cache file is kept; an unreadable one is ignored and rebuilt."""
    db = Path(settings.db_path)
    if not db.exists():
        raise FileNotFoundError(f"{db} not found: run `bt sync` first")
    key = cache_key(db, settings.min_coverage)
    cdir = _cache_dir(db)
    path = cdir / f"marketdata-{key}.pkl"
    if use_cache and path.exists():
        try:
            with path.open("rb") as f:
                if pickle.load(f) == key:
                    md = pickle.load(f)
                    if isinstance(md, MarketData):
                        md.db_path = db  # data.daily() reads the real database
                        return md, "cache"
        except Exception:  # noqa: BLE001 - truncated or from another code version
            pass
    md = data.load(db, min_coverage=settings.min_coverage)
    if use_cache:
        _store(cdir, path, key, md)
    return md, "db"


def _store(cdir: Path, path: Path, key: str, md: MarketData) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        cdir.mkdir(parents=True, exist_ok=True)
        with tmp.open("wb") as f:
            pickle.dump(key, f, protocol=5)
            pickle.dump(md, f, protocol=5)
        os.replace(tmp, path)
        for old in cdir.glob("marketdata-*.pkl"):
            if old != path:
                old.unlink(missing_ok=True)
    except OSError as err:  # a cache is optional: disk full, read-only folder
        print(f"cache not written: {err}", file=sys.stderr)
        tmp.unlink(missing_ok=True)


# --- one job -----------------------------------------------------------------

@dataclass
class Task:
    job: Job
    overrides: dict = field(default_factory=dict)
    label: str = ""

    @property
    def name(self) -> str:
        return f"{self.job.name} [{self.label}]" if self.label else self.job.name


def execute(task: Task, settings: Settings, md: MarketData, report_dir: Path | None) -> dict:
    """Run one job exactly as its own entry point would, without saving, and
    return plain data only."""
    job = task.job
    if job.kind == "broken":
        raise RuntimeError(job.error)
    s = job_settings(job, settings, task.overrides)
    kw = {"report_dir": report_dir, "save": False}
    if job.kind == "weights":
        out = runner.run(md, s, runner.strategy_factory(job.family, s), **kw)
    elif job.kind == "orders":
        from strategies import swing
        out = swing.run(md, s, _module(job.family).make, job.family, **kw)
    elif job.kind == "dca":
        out = _module(job.family).run_variant(md, s, job.variant, **kw)
    elif job.kind == "flow":
        mod = _module(job.family)
        out = runner.run(md, s, lambda: mod.build(job.variant, mod.variants(s)[job.variant]), **kw)
    else:
        raise RuntimeError(f"unknown job kind {job.kind!r}")
    return {"strategy": out["strategy"], "params": out["params"],
            "snapshot": out["snapshot"], "code": out["code"],
            "reports": [str(p) for p in out["reports"]],
            "periods": [{k: p[k] for k in ("period", "benchmark", "summary", "bench_summary")}
                        for p in out["periods"]]}


# --- processes and memory ----------------------------------------------------

def mem_available_mb() -> float:
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024
    return float("inf")


def _status_kb(field_name: str, pid: str = "self") -> int:
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith(field_name + ":"):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def default_jobs(n_tasks: int, est_mb: float = EST_JOB_MB) -> int:
    cpus = max(1, (os.cpu_count() or 2) - CPU_SPARE)
    fit = int((mem_available_mb() - RESERVE_MB) // est_mb)
    return max(1, min(cpus, fit, n_tasks))


def lower_priority() -> None:
    """Be the first thing the kernel kills and the last to get CPU."""
    with contextlib.suppress(OSError, AttributeError):
        os.nice(10)
    with contextlib.suppress(OSError):
        Path("/proc/self/oom_score_adj").write_text("1000")


def _child(conn, task: Task, settings: Settings, md: MarketData, report_dir) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the parent stops us
    with contextlib.suppress(Exception):  # die with the parent (Linux PR_SET_PDEATHSIG)
        import ctypes
        ctypes.CDLL(None).prctl(1, int(signal.SIGTERM))
    start_kb = _status_kb("VmRSS")
    try:
        msg = {"ok": True, "data": execute(task, settings, md, report_dir)}
    except BaseException as err:  # noqa: BLE001 - whatever it was, tell the parent
        where = traceback.extract_tb(err.__traceback__)[-1]
        msg = {"ok": False, "error": f"{type(err).__name__}: {err} "
                                     f"({Path(where.filename).name}:{where.lineno})"}
    msg["grew_mb"] = max(0, _status_kb("VmHWM") - start_kb) / 1024
    conn.send(msg)
    conn.close()


@dataclass
class Result:
    task: Task
    ok: bool
    seconds: float
    run_at: str
    data: dict | None = None
    error: str = ""
    grew_mb: float = 0.0


@dataclass
class _Running:
    proc: object
    conn: object
    task: Task
    t0: float
    run_at: str
    rss0_kb: int


class Interrupted(Exception):
    def __init__(self, stopped: list[Task]):
        super().__init__(f"interrupted, {len(stopped)} running job(s) stopped")
        self.stopped = stopped


@dataclass
class BatchStats:
    wall: float = 0.0
    sum_jobs: float = 0.0
    lowest_avail_mb: float = float("inf")
    max_grew_mb: float = 0.0


def run_batch(tasks: list[Task], md: MarketData, settings: Settings, *, jobs: int | None = None,
              report_dir: Path | None = None, on_done=None, stats: BatchStats | None = None,
              poll: float = 0.5) -> list[Result]:
    """Run tasks, one forked process each, at most `jobs` at once (default:
    default_jobs) and only while memory allows. Failed or killed jobs come back
    as Result(ok=False). on_done(result) is called as each finishes."""
    ctx = multiprocessing.get_context("fork")
    stats = stats if stats is not None else BatchStats()
    cap = jobs or default_jobs(len(tasks))
    est = float(EST_JOB_MB)
    pending, running, done = deque(tasks), [], []
    gc.collect()
    gc.freeze()  # the collector must not touch (and so copy) shared pages in the workers
    t_start = time.monotonic()
    try:
        while pending or running:
            avail = mem_available_mb()
            stats.lowest_avail_mb = min(stats.lowest_avail_mb, avail)
            # What the running jobs have yet to grow into, so a job that has just
            # started is not mistaken for free memory.
            ahead = sum(max(0.0, est - (_status_kb("VmRSS", str(r.proc.pid)) - r.rss0_kb) / 1024)
                        for r in running)
            while pending and len(running) < cap and (not running or avail - ahead - est >= RESERVE_MB):
                task = pending.popleft()
                recv, send = ctx.Pipe(duplex=False)
                proc = ctx.Process(target=_child, args=(send, task, settings, md, report_dir), daemon=True)
                run_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                proc.start()
                send.close()
                running.append(_Running(proc, recv, task, time.monotonic(), run_at, _status_kb("VmRSS")))
                ahead += est
            ready = multiprocessing.connection.wait([r.conn for r in running], timeout=poll)
            for r in [r for r in running if r.conn in ready]:
                running.remove(r)
                res = _collect(r)
                est = max(est, res.grew_mb * 1.1)
                stats.max_grew_mb = max(stats.max_grew_mb, res.grew_mb)
                stats.sum_jobs += res.seconds
                done.append(res)
                if on_done:
                    on_done(res)
    except BaseException as err:
        stopped = [r.task for r in running]
        _stop(running)
        if isinstance(err, KeyboardInterrupt):
            raise Interrupted(stopped) from None
        raise
    finally:
        gc.unfreeze()
        stats.wall = time.monotonic() - t_start
    return done


def _collect(r: _Running) -> Result:
    try:
        msg = r.conn.recv()
    except (EOFError, OSError):
        msg = None
    r.conn.close()
    r.proc.join()
    seconds = time.monotonic() - r.t0
    if msg is None:
        code = r.proc.exitcode
        why = (f"killed by signal {-code}" + (" (out of memory?)" if code == -signal.SIGKILL else "")
               if code is not None and code < 0 else f"exited with code {code} without a result")
        return Result(r.task, False, seconds, r.run_at, error=why)
    return Result(r.task, msg["ok"], seconds, r.run_at, data=msg.get("data"),
                  error=msg.get("error", ""), grew_mb=msg.get("grew_mb", 0.0))


def _stop(running: list[_Running]) -> None:
    for r in running:
        if r.proc.is_alive():
            r.proc.terminate()
    deadline = time.monotonic() + 5
    for r in running:
        r.proc.join(max(0.0, deadline - time.monotonic()))
        if r.proc.is_alive():
            r.proc.kill()
            r.proc.join()
        r.conn.close()


# --- lab.db ------------------------------------------------------------------

def lab_paths(settings: Settings) -> tuple[Path, Path]:
    d = Path(settings.db_path).parent
    return d / "lab.db", d / "lab.lock"


@contextlib.contextmanager
def lab_lock(path: Path):
    """One suite run at a time: they would fight for memory and for lab.db."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.seek(0)
        raise SystemExit(f"another suite run is in progress (pid {f.read().strip() or '?'}, "
                         f"lock {path}). Wait for it to finish.") from None
    try:
        f.truncate(0)
        f.write(str(os.getpid()))
        f.flush()
        yield
    finally:
        f.close()  # closing releases the lock


def _max_run_id(con: sqlite3.Connection) -> int:
    try:
        return con.execute("SELECT COALESCE(MAX(id), 0) FROM backtest_runs").fetchone()[0]
    except sqlite3.OperationalError:
        return 0


def save_result(lab_db: Path, batch: str, kind: str, res: Result, *, snapshot: str, code: str,
                data_end: str) -> list[int]:
    """backtest_runs rows through results.save, then the lab_jobs row. Returns
    the backtest_runs ids written (this process is the only writer: the lock)."""
    task, ids = res.task, []
    snap, ver = snapshot, code
    if res.ok and res.data:
        d = res.data
        snap, ver = d["snapshot"], d["code"]
        con = sqlite3.connect(lab_db)
        try:
            before = _max_run_id(con)
        finally:
            con.close()
        results.save(lab_db, res.run_at, d["strategy"], d["params"], d["periods"],
                     d["reports"][0] if d["reports"] else "", snapshot=snap, code=ver)
    con = sqlite3.connect(lab_db)
    try:
        if res.ok and res.data:
            ids = [r[0] for r in con.execute("SELECT id FROM backtest_runs WHERE id > ? ORDER BY id", (before,))]
        con.executescript(LAB_SCHEMA)
        con.execute(
            "INSERT INTO lab_jobs (batch, kind, job, strategy, overrides, status, error, seconds, run_at,"
            " snapshot, code, data_end, run_ids) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (batch, kind, task.name, task.job.family, json.dumps(task.overrides, sort_keys=True),
             "ok" if res.ok else "failed", "" if res.ok else res.error, round(res.seconds, 2), res.run_at,
             snap, ver, data_end, json.dumps(ids)))
        con.commit()
    finally:
        con.close()
    return ids


# --- output ------------------------------------------------------------------

def _period(res: Result, name: str) -> dict | None:
    if not res.ok or not res.data:
        return None
    return next((p["summary"] for p in res.data["periods"] if p["period"] == name), None)


def _pct(v) -> str:
    return "-" if v is None else f"{v * 100:.1f}%"


def _num(v) -> str:
    return "-" if v is None else f"{v:.2f}"


def _cells(res: Result, period: str) -> list[str]:
    s = _period(res, period)
    if s is None:
        return ["-"] * 4
    return [_num(s["sharpe"]), _pct(s["cagr"]), _pct(s["max_drawdown"]), str(s["trades"])]


def table(head: list[str], rows: list[list[str]], left: tuple = (0,)) -> str:
    """Plain columns, those in `left` left-aligned, the rest right-aligned."""
    cols = list(zip(head, *rows))
    w = [max(len(c) for c in col) for col in cols]
    line = lambda r: "  ".join((c.ljust(n) if i in left else c.rjust(n)) for i, (c, n) in enumerate(zip(r, w)))  # noqa: E731
    return "\n".join([line(head), "  ".join("-" * n for n in w), *map(line, rows)])


def _line(i: int, n: int, res: Result) -> str:
    base = f"[{i:>{len(str(n))}}/{n}] {res.seconds:6.1f}s  "
    if not res.ok:
        return f"{base}FAILED  {res.task.name}: {res.error}"
    d, t = _period(res, "design"), _period(res, "test")
    bits = [f"{p} Sharpe {_num(s['sharpe'])} CAGR {_pct(s['cagr'])}"
            for p, s in (("design", d), ("test", t)) if s]
    return f"{base}ok      {res.task.name}  " + " | ".join(bits)


def _footer(results_: list[Result], stats: BatchStats, how: str) -> str:
    failed = sum(not r.ok for r in results_)
    return (f"{len(results_)} jobs, {failed} failed. Wall {stats.wall:.0f}s, sum of job times "
            f"{stats.sum_jobs:.0f}s, largest job grew {stats.max_grew_mb:.0f} MB, lowest MemAvailable "
            f"{stats.lowest_avail_mb / 1024:.1f} GB. Market from {how}.")


def run_table(results_: list[Result]) -> str:
    head = ["job", "status", "secs", "design Sharpe", "CAGR", "maxDD", "trades",
            "test Sharpe", "CAGR", "maxDD", "trades"]
    rows = [[r.task.name, "ok" if r.ok else "FAILED", f"{r.seconds:.0f}", *_cells(r, "design"),
             *_cells(r, "test")] for r in sorted(results_, key=lambda r: r.task.name)]
    return table(head, rows)


def rank_design(results_: list[Result]) -> list[Result]:
    """Best first by design-period Sharpe, then CAGR. Jobs with no design
    period (failed, or no data) go last. The test period is never looked at."""
    def key(r: Result):
        s = _period(r, "design")
        if s is None:
            return (1, 0.0, 0.0)
        return (0, -(s["sharpe"] if s["sharpe"] is not None else float("-inf")), -s["cagr"])
    return sorted(results_, key=key)


def sweep_table(results_: list[Result]) -> str:
    head = ["#", "settings", "design Sharpe", "CAGR", "maxDD", "trades", "|", "test Sharpe", "CAGR",
            "maxDD", "trades"]
    rows = []
    for i, r in enumerate(rank_design(results_), 1):
        name = r.task.label + (" *" if not r.task.overrides else "")
        if not r.ok:
            rows.append([str(i), name, "FAILED: " + r.error[:60]] + [""] * 8)
            continue
        rows.append([str(i), name, *_cells(r, "design"), "|", *_cells(r, "test")])
    return table(head, rows, left=(1,))


SWEEP_NOTE = ("Ranked by the design period only. The test columns are there to check a choice, "
              "not to make it: picking the row that looks best on test would be overfitting the test period.\n"
              "* = the current radar.toml settings.")


# --- commands ----------------------------------------------------------------

def _settings(args) -> Settings:
    settings = config.load(args.config)
    if args.db:
        settings = dataclasses.replace(settings, db_path=Path(args.db))
    return settings


def _terminate(*_) -> None:
    raise KeyboardInterrupt  # `kill` stops the batch as Ctrl-C does


def _execute(kind: str, tasks: list[Task], settings: Settings, args, report_dir: Path | None,
             save: bool = True) -> int:
    lab_db, lock = lab_paths(settings)
    batch = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with lab_lock(lock):
        lower_priority()
        signal.signal(signal.SIGTERM, _terminate)
        t0 = time.monotonic()
        md, how = load_market(settings)
        load_s = time.monotonic() - t0
        gc.collect()
        n = len(tasks)
        jobs = args.jobs or default_jobs(n)
        print(f"market loaded from {how} in {load_s:.1f}s; MemAvailable "
              f"{mem_available_mb() / 1024:.1f} GB; {n} job(s), {jobs} at a time", flush=True)
        snap, _ = data.snapshot(settings.db_path)
        code, data_end = runner.code_version(), md.close.index[-1].date().isoformat()
        count = itertools.count(1)
        stats = BatchStats()

        def finished(res: Result) -> None:
            print(_line(next(count), n, res), flush=True)
            if save:
                try:
                    save_result(lab_db, batch, kind, res, snapshot=snap, code=code, data_end=data_end)
                except Exception as err:  # noqa: BLE001 - keep the batch going
                    print(f"  could not save {res.task.name} to {lab_db}: {err}", file=sys.stderr)

        try:
            done = run_batch(tasks, md, settings, jobs=jobs, report_dir=report_dir,
                             on_done=finished, stats=stats)
        except Interrupted as err:
            print(f"\n{err}: " + ", ".join(t.name for t in err.stopped) + ". Finished jobs are saved.",
                  file=sys.stderr)
            return 130
    print()
    print(sweep_table(done) if kind == "sweep" else run_table(done))
    if kind == "sweep":
        print("\n" + SWEEP_NOTE)
    for r in done:
        if not r.ok:
            print(f"FAILED {r.task.name}: {r.error}")
    print("\n" + _footer(done, stats, how))
    if save:
        print(f"saved to {lab_db} (batch {batch})")
    return 1 if any(not r.ok for r in done) else 0


def cmd_run(args) -> int:
    settings = _settings(args)
    jobs = select(discover(settings), args.names)
    if args.list:
        print("\n".join(f"{j.name:<36}{j.kind}" for j in jobs))
        return 0
    report_dir = None if args.no_reports else runner.BACKTEST_DIR / "reports"
    return _execute("run", [Task(j) for j in jobs], settings, args, report_dir, save=not args.no_save)


def cmd_sweep(args) -> int:
    settings = _settings(args)
    registry = discover(settings)
    job = registry.get(args.strategy)
    if job is None:
        group = [k for k, j in registry.items() if j.family == args.strategy and j.variant]
        if group:
            raise SystemExit(f"{args.strategy} has variants; sweep one of: {', '.join(group)}")
        raise SystemExit(f"unknown strategy {args.strategy!r}. Valid names:\n  " + "\n  ".join(registry))
    if job.kind == "broken":
        raise SystemExit(f"{job.name} does not load: {job.error}")
    valid = sweep_keys(job, settings)
    grid = parse_grid(args.grid, valid)
    n = 1
    for v in grid.values():
        n *= len(v)
    if n > args.max:
        raise SystemExit(f"{n} combinations is more than --max {args.max}; narrow the grid or raise --max")
    current = {k: valid[k] for k in grid}
    tasks = [Task(job, {}, "current")]
    tasks += [Task(job, o, label_of(o)) for o in combos(grid) if o != current]
    if len(tasks) < n + 1:
        print("one combination equals the current settings and runs only as 'current'")
    return _execute("sweep", tasks, settings, args, report_dir=None)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="radar_backtest.suite", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--config", default=str(runner.BACKTEST_DIR.parent / "radar.toml"))
        p.add_argument("--db", help="database to read instead of radar.toml's db_path")
        p.add_argument("--jobs", type=int, help="processes at once (default: by CPU and free memory)")

    r = sub.add_parser("run", help="run every strategy and variant, or those named")
    r.add_argument("names", nargs="*", help="job names (near_high, dca:capped, dca = all its variants)")
    r.add_argument("--list", action="store_true", help="print the job names and exit")
    r.add_argument("--no-save", action="store_true", help="don't write to lab.db")
    r.add_argument("--no-reports", action="store_true", help="don't write report files")
    common(r)
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("sweep", help="try parameter overrides on one strategy, ranked by the design period")
    s.add_argument("strategy", help="job name, e.g. near_high or dca:capped")
    s.add_argument("--grid", action="append", required=True, metavar="KEY=V1,V2",
                   help="values to try for a parameter (repeat for more; combinations are the product)")
    s.add_argument("--max", type=int, default=200, help="refuse more combinations than this (default 200)")
    common(s)
    s.set_defaults(func=cmd_sweep)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
