"""python -m radar_backtest.backup [--to DIR] [--install | --verify | --status]

Keeps copies of the private data release on another disk: the paper portfolios
and alert history (state.db.gz) once a day, which nothing can rebuild, and the
whole market database (radar.db.gz) once a week. Every copy is checked against
the release's checksum, unpacked and tested as a database before it counts. No
copy is ever deleted, and the release is only read.

`--install` sets up an hourly systemd user timer. Most runs find the day's copy
already there and stop at once; the point is that a laptop which was asleep,
off or offline catches up soon after it is back.

Once a day it checks in by updating laptop/backup.json in the data repo: "ok"
after a good backup, "failing" once backups have kept failing for a few hours.
.github/workflows/watch.yml reads that file and sends the Telegram message, also
when check-ins stop because this machine is off.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import fcntl
import gzip
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import sync
from .sync import SyncError

BACKTEST_DIR = Path(__file__).resolve().parent.parent
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
UNIT = "stocks-backup"
LOW_SPACE = 20 << 30       # say so while there is still time to act
ALERT_TRIES = 3            # failures in a row, and...
ALERT_HOURS = 2            # ...how long since the first of them, before it is reported
CHECKIN_FILE = "laptop/backup.json"  # in the data repo; read by watch.yml


class Kind:
    def __init__(self, name: str, asset: str, days: int, table: str):
        self.name, self.asset, self.days, self.table = name, asset, days, table


KINDS = (Kind("state", "state.db.gz", 1, "paper_portfolios"),
         Kind("market", "radar.db.gz", 7, "prices"))


# ---- what is there ----------------------------------------------------------

def read_log(store: Path) -> dict:
    """backups.json: {"copies": [...]}. A damaged file stops
    the run: starting over would forget what is there."""
    path = store / "backups.json"
    if not path.exists():
        return {"copies": []}
    try:
        return json.loads(path.read_text())
    except ValueError:
        raise SyncError(f"{path} is damaged; the copies next to it are untouched.") from None


def write_log(store: Path, log: dict) -> None:
    tmp = store / "backups.json.tmp"
    tmp.write_text(json.dumps(log, indent=1) + "\n")
    os.replace(tmp, store / "backups.json")


def newest(log: dict, kind: Kind) -> dict | None:
    return max((c for c in log["copies"] if c["kind"] == kind.name), key=lambda c: c["day"], default=None)


def due(log: dict, kind: Kind, store: Path, today: dt.date) -> bool:
    last = newest(log, kind)
    if last is None or not (store / last["file"]).is_file():
        return True
    return (today - dt.date.fromisoformat(last["checked"])).days >= kind.days


# ---- one copy ---------------------------------------------------------------

def check_copy(gz: Path, kind: Kind) -> None:
    """Unpack next to the copy and test the database, then drop the unpacked file."""
    tmp = gz.with_name(gz.name + ".check")
    try:
        sync.need_space(gz.parent, int(sync.unpacked_size(gz) * 1.02) + (64 << 20), f"checking {gz.name}")
        with gzip.open(gz, "rb") as src, tmp.open("wb") as out:
            shutil.copyfileobj(src, out, sync.CHUNK)
        con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        try:
            ok = con.execute("PRAGMA quick_check").fetchone()[0]
            if ok != "ok":
                raise SyncError(f"{gz.name} failed the database check ({ok}).")
            if not con.execute(f"SELECT EXISTS (SELECT 1 FROM {kind.table})").fetchone()[0]:
                raise SyncError(f"{gz.name} has an empty {kind.table} table.")
        finally:
            con.close()
    except (OSError, EOFError, sqlite3.DatabaseError) as e:
        raise SyncError(f"{gz.name} is not a sound copy ({e}).") from None
    finally:
        for p in (tmp, tmp.with_name(tmp.name + "-wal"), tmp.with_name(tmp.name + "-shm")):
            p.unlink(missing_ok=True)


def copy(kind: Kind, release: dict, token: str, store: Path, log: dict, today: dt.date) -> str:
    # The daily run swaps names while it saves, so .new can be the only one.
    asset = sync.find_asset(release, kind.asset, kind.asset + ".new")
    if asset is None:
        raise SyncError(f"The release has no {kind.asset}.")
    digest = sync.asset_digest(asset)
    if not digest:
        raise SyncError(f"The release lists no checksum for {kind.asset}.")
    last = newest(log, kind)
    if last and last["sha256"] == digest and (store / last["file"]).is_file():
        last["checked"] = today.isoformat()
        return f"{kind.name}: unchanged since {last['day']}, nothing to copy"
    folder = store / kind.name
    folder.mkdir(mode=0o700, exist_ok=True)
    part = sync.download(asset, token, folder)
    sync.verify(part, digest)
    check_copy(part, kind)
    stem = kind.asset.split(".")[0]
    final = folder / f"{stem}-{today.isoformat()}.db.gz"
    n = 2
    while final.exists():  # never replace a copy
        final = folder / f"{stem}-{today.isoformat()}-{n}.db.gz"
        n += 1
    os.replace(part, final)
    part.with_name(part.name + ".digest").unlink(missing_ok=True)
    final.chmod(0o400)
    log["copies"].append({"kind": kind.name, "day": today.isoformat(), "checked": today.isoformat(),
                          "file": str(final.relative_to(store)), "size": final.stat().st_size,
                          "sha256": digest, "updated_at": asset.get("updated_at")})
    return f"{kind.name}: saved {final.name} ({final.stat().st_size / 1e6:,.1f} MB), checked"


# ---- check-in ---------------------------------------------------------------

def _state_file() -> Path:
    return STATE_DIR / f"{UNIT}.json"  # not on the backup disk, which may be what failed


def read_state() -> dict:
    """{"failing": {since, tries, error}, "reported": {status, day}}, each optional."""
    try:
        return json.loads(_state_file().read_text())
    except (OSError, ValueError):
        return {}


def write_state(state: dict) -> None:
    _state_file().parent.mkdir(parents=True, exist_ok=True)
    _state_file().write_text(json.dumps(state) + "\n")


def _api(method: str, path: str, token: str, body: dict | None = None) -> dict | None:
    """One GitHub API call; None for 404. No redirects, so the token stays there."""
    req = urllib.request.Request(f"{sync.API}/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": sync.UA,
                                          "Accept": "application/vnd.github+json"})
    try:
        with sync._OPENER.open(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if method == "GET" and e.code == 404:
            return None
        raise SyncError(f"GitHub answered {e.code}.") from None
    except (OSError, ValueError) as e:
        raise SyncError(f"No good answer from GitHub ({type(e).__name__}).") from None


def check_in(report: dict) -> None:
    """Commit the report as CHECKIN_FILE on the data repo's default branch."""
    token, path = sync.find_token(), f"repos/{sync.repo()}/contents/{CHECKIN_FILE}"
    old = _api("GET", path, token)
    body = {"message": f"Laptop backup check-in: {report['status']}",
            "content": base64.b64encode((json.dumps(report, indent=1) + "\n").encode()).decode()}
    if old:
        body["sha"] = old["sha"]
    _api("PUT", path, token, body)


def note(errors: list[str], last_day: str, now: dt.datetime, send=check_in) -> None:
    """Remember the outcome of this run and check in if there is news: the
    first good run of a day, or failures that have lasted. A check-in that
    does not get through is tried again by the next run."""
    state = read_state()
    if errors:
        f = state["failing"] = state.get("failing") or {"since": now.isoformat(timespec="seconds"), "tries": 0}
        f["tries"] += 1
        f["error"] = "; ".join(errors)
        lasted = now - dt.datetime.fromisoformat(f["since"]) >= dt.timedelta(hours=ALERT_HOURS)
        status = "failing" if f["tries"] >= ALERT_TRIES and lasted else None
    else:
        state.pop("failing", None)
        status = "ok"
    news = {"status": status, "day": now.date().isoformat()}
    if status and state.get("reported") != news:
        report = {"status": status, "at": now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "last_state_copy": last_day}
        if errors:
            since = dt.datetime.fromisoformat(state["failing"]["since"]).astimezone(dt.timezone.utc)
            report |= {"since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "error": state["failing"]["error"]}
        try:
            send(report)
            state["reported"] = news
            print(f"checked in with GitHub: {status}")
        except SyncError as e:
            print(f"warning: could not check in with GitHub, will try again: {e}", file=sys.stderr)
    write_state(state)


# ---- commands ---------------------------------------------------------------

def run(store: Path, now: dt.datetime | None = None, force: bool = False, send=check_in) -> int:
    """Make the copies that are due, and keep count of failures."""
    now, errors, last = now or dt.datetime.now(), [], "unknown"
    try:
        last = _run(store, now.date(), force, errors)
    except Exception as e:  # noqa: BLE001 - whatever broke, it must be told
        errors.append(str(e) if isinstance(e, SyncError) else f"{type(e).__name__}: {e}")
    if last is None:  # another run is at it, and will tell
        return 0
    note(errors, last, now, send)
    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    return 1 if errors else 0


def _run(store: Path, today: dt.date, force: bool, errors: list[str]) -> str | None:
    """Adds what went wrong to errors; returns the day of the newest state
    copy, or None if another run holds the lock. The folder must exist already: when the disk isn't mounted it
    doesn't, and nothing lands on the wrong disk."""
    if not store.is_dir():
        raise SyncError(f"{store} is missing. Is the disk mounted?")
    with (store / "backup.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another backup is already running")
            return None
        log = read_log(store)
        todo = [k for k in KINDS if force or due(log, k, store, today)]
        if not todo:
            print("nothing due")
        release = None
        if todo:
            try:
                token = sync.find_token()
                release = sync.fetch_release(token)
            except SyncError as e:
                errors.append(str(e))
        for kind in todo if release else ():  # one failing never stops the other
            try:
                print(copy(kind, release, token, store, log, today), flush=True)
                write_log(store, log)
            except (SyncError, OSError) as e:
                errors.append(f"{kind.name}: {e}")
        free = sync.free_bytes(store)
        if free < LOW_SPACE:
            errors.append(f"only {free / 1e9:.0f} GB free in {store}.")
        last = newest(log, KINDS[0])
        return last["day"] if last else "none"


def verify_all(store: Path) -> int:
    bad = 0
    for c in read_log(store)["copies"]:
        path = store / c["file"]
        ok = path.is_file() and sync.sha256_file(path) == c["sha256"]
        bad += not ok
        print(f"{'ok ' if ok else 'BAD'} {c['file']}")
    print(f"{bad} damaged or missing" if bad else "every copy is intact")
    return 1 if bad else 0


def status(store: Path) -> int:
    log = read_log(store)
    for kind in KINDS:
        cs, last = [c for c in log["copies"] if c["kind"] == kind.name], newest(log, kind)
        print(f"{kind.name}: {len(cs)} copies, {sum(c['size'] for c in cs) / 1e9:.2f} GB, "
              + (f"newest {last['day']}, last checked {last['checked']}" if last else "none yet"))
    state = read_state()
    if state.get("failing"):
        print(f"FAILING since {state['failing']['since']}: {state['failing']['error']}")
    told = state.get("reported")
    print(f"last check-in with GitHub: {told['day'] + ', ' + told['status'] if told else 'none yet'}")
    print(f"free: {sync.free_bytes(store) / 1e9:.0f} GB in {store}")
    return 0


def units(store: Path) -> dict[str, str]:
    q = lambda p: '"' + str(p).replace("%", "%%") + '"'  # noqa: E731
    return {
        f"{UNIT}.service": f"""[Unit]
Description=Copy the stocks database and paper portfolios to the backup disk

[Service]
Type=oneshot
WorkingDirectory={str(BACKTEST_DIR).replace('%', '%%')}
ExecStart={q(sys.executable)} -m radar_backtest.backup --to {q(store)}
Nice=10
IOSchedulingClass=idle
TimeoutStartSec=2h
""",
        f"{UNIT}.timer": """[Unit]
Description=Hourly check for a due stocks backup

[Timer]
OnCalendar=*:20
RandomizedDelaySec=120
Persistent=true

[Install]
WantedBy=timers.target
"""}


def install(store: Path) -> int:
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = CONFIG_DIR / "systemd" / "user"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in units(store).items():
        (folder / name).write_text(text)
    for cmd in (["daemon-reload"], ["enable", "--now", f"{UNIT}.timer"]):
        subprocess.run(["systemctl", "--user", *cmd], check=True)
    print(f"{UNIT}.timer is on; copies go to {store}")
    return 0


def installed_store() -> Path | None:
    """The folder the installed timer writes to."""
    try:
        text = (CONFIG_DIR / "systemd" / "user" / f"{UNIT}.service").read_text()
        return Path(text.split('--to "', 1)[1].split('"', 1)[0].replace("%%", "%"))
    except (OSError, IndexError):
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="radar_backtest.backup", description="Back up the data release to another disk.")
    ap.add_argument("--to", type=Path, help="backup folder (default: the installed timer's)")
    ap.add_argument("--force", action="store_true", help="copy now even if nothing is due")
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--install", action="store_true", help="create the folder and an hourly systemd user timer")
    what.add_argument("--verify", action="store_true", help="recheck the checksum of every copy")
    what.add_argument("--status", action="store_true", help="what is backed up")
    args = ap.parse_args(argv)
    store = args.to or installed_store()
    if store is None:
        ap.error("say where with --to DIR (a folder on another disk)")
    store = store.expanduser().absolute()
    try:
        if args.install:
            return install(store)
        if (args.verify or args.status) and not store.is_dir():
            raise SyncError(f"{store} is missing. Is the disk mounted?")
        if args.verify:
            return verify_all(store)
        if args.status:
            return status(store)
        return run(store, force=args.force)
    except SyncError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
