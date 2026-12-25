"""python -m radar_backtest.sync [--check] [--force] [--pinned | --all]

Downloads the saved market database from the `data` release of the private
data repo (README "Daily run") and swaps it in as data/radar.db, or fetches the
pinned snapshots the baselines name. It only reads from GitHub, and never
touches state.db.

The token comes from GH_TOKEN, GITHUB_TOKEN, `gh auth token` or the saved git
login, in that order. It is sent to api.github.com only (the asset download
redirects to a storage host, which gets no Authorization) and is never printed.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import gzip
import hashlib
import http.client
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import config

API = "https://api.github.com"
DEFAULT_REPO = "Antonio-1110/stocks_but_fr-data"
TAG = "data"
ASSET = "radar.db.gz"
UA = "radar-backtest"
TRIES = 4
CHUNK = 1 << 20
NO_TOKEN = ("No GitHub token found. Sign in with `gh auth login`, or run `git credential approve` "
            "with your GitHub login, or set GH_TOKEN, then run this again.")


class SyncError(Exception):
    """Anything the user should read and act on. Never carries the token."""


# ---- token -----------------------------------------------------------------

def find_token() -> str:
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name, "").strip():
            return os.environ[name].strip()
    for fn in (_from_gh, _from_git):
        tok = fn()
        if tok:
            return tok
    raise SyncError(NO_TOKEN)


def _run(cmd: list[str], stdin: str | None = None) -> str:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=20, env=env)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def _from_gh() -> str:
    return _run(["gh", "auth", "token"]).strip() if shutil.which("gh") else ""


def _from_git() -> str:
    out = _run(["git", "credential", "fill"], "protocol=https\nhost=github.com\n\n")
    for line in out.splitlines():
        if line.startswith("password="):
            return line[len("password="):].strip()
    return ""


# ---- http ------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)
_REDIRECTS = (301, 302, 303, 307, 308)


def _open(url: str, token: str, headers: dict | None = None):
    """GET, following redirects by hand: Authorization goes to the API host only."""
    for _ in range(6):
        h = {"User-Agent": UA, **(headers or {})}
        if urlsplit(url).netloc == urlsplit(API).netloc:
            h["Authorization"] = f"Bearer {token}"
        try:
            return _OPENER.open(urllib.request.Request(url, headers=h), timeout=60)
        except urllib.error.HTTPError as e:
            if e.code not in _REDIRECTS or not e.headers.get("Location"):
                raise
            url = urljoin(url, e.headers["Location"])
            e.close()
    raise SyncError("Too many redirects from GitHub.")


def _retryable(e: Exception) -> bool:
    if isinstance(e, urllib.error.HTTPError):
        return e.code >= 500 or e.code == 429
    return isinstance(e, (OSError, EOFError, http.client.HTTPException))


def _retry(fn):
    """Run fn, retrying network errors and 5xx with backoff. HTTP errors that
    are final become a SyncError that names the status, never the URL."""
    for n in range(1, TRIES + 1):
        try:
            return fn()
        except SyncError:
            raise
        except Exception as e:  # noqa: BLE001
            if isinstance(e, urllib.error.HTTPError) and not _retryable(e):
                raise SyncError(_http_hint(e.code)) from None
            if not _retryable(e):
                raise
            if n == TRIES:
                raise SyncError(f"Network trouble talking to GitHub, gave up after {TRIES} tries "
                                f"({type(e).__name__}).") from None
            time.sleep(2 ** n)


def _http_hint(code: int) -> str:
    if code in (401, 403, 404):
        return (f"GitHub answered {code}: the token cannot see the data repo "
                "(or the release is missing). Sign in again with `gh auth login`.")
    return f"GitHub answered {code}."


# ---- release ---------------------------------------------------------------

def repo() -> str:
    return os.environ.get("DATA_REPO") or DEFAULT_REPO


def fetch_release(token: str) -> dict:
    url = f"{API}/repos/{repo()}/releases/tags/{TAG}"

    def go():
        with _open(url, token, {"Accept": "application/vnd.github+json"}) as r:
            return json.load(r)
    return _retry(go)


def find_asset(release: dict, *names: str) -> dict | None:
    by_name = {a["name"]: a for a in release.get("assets", [])}
    return next((by_name[n] for n in names if n in by_name), None)


def asset_digest(asset: dict) -> str:
    """Hex sha256 the release lists for the asset ("" if it lists none)."""
    d = asset.get("digest") or ""
    return d.split(":", 1)[1] if d.startswith("sha256:") else ""


# ---- progress --------------------------------------------------------------

class Progress:
    """One updating line on a TTY, otherwise a line about every 10%."""

    def __init__(self, label: str, total: int):
        self.label, self.total, self.step = label, max(total, 1), -1
        self.tty = sys.stdout.isatty()

    def update(self, done: int) -> None:
        pct = min(100, done * 100 // self.total)
        if self.tty:
            print(f"\r{self.label}: {pct:3d}%  {done / 1e6:,.0f}/{self.total / 1e6:,.0f} MB", end="", flush=True)
        elif pct // 10 > self.step:
            self.step = pct // 10
            print(f"{self.label}: {pct}%", flush=True)

    def done(self) -> None:
        if self.tty:
            print()


# ---- download --------------------------------------------------------------

def free_bytes(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    u = shutil.disk_usage(path)
    return u.free


def need_space(path: Path, need: int, what: str) -> None:
    free = free_bytes(path)
    if free < need:
        raise SyncError(f"Not enough disk space for {what} in {path}: need about {need / 1e9:.1f} GB, "
                        f"{free / 1e9:.1f} GB free.")


def unpacked_size(gz: Path) -> int:
    """gzip ISIZE (the last 4 bytes, mod 2^32), or a conservative 4x if it looks wrong."""
    size = gz.stat().st_size
    with gz.open("rb") as f:
        f.seek(-4, os.SEEK_END)
        isize = int.from_bytes(f.read(4), "little")
    return isize if isize >= size else 4 * size


def sha256_file(path: Path, label: str = "") -> str:
    h, done, total = hashlib.sha256(), 0, path.stat().st_size
    prog = Progress(label, total) if label else None
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
            done += len(chunk)
            if prog:
                prog.update(done)
    if prog:
        prog.done()
    return h.hexdigest()


def _drop(*paths: Path) -> None:
    for p in paths:
        p.unlink(missing_ok=True)


def download(asset: dict, token: str, snap_dir: Path) -> Path:
    """Fetch the asset into snap_dir/<name>.part (resuming a part of the same
    digest) and return the part's path once it is complete."""
    name, size, digest = asset["name"], int(asset["size"]), asset_digest(asset) or f"{asset['id']}:{asset.get('updated_at', '')}"
    part, side = snap_dir / f"{name}.part", snap_dir / f"{name}.part.digest"
    snap_dir.mkdir(parents=True, exist_ok=True)
    if part.exists() and (not side.exists() or side.read_text().strip() != digest):
        _drop(part, side)
    side.write_text(digest)
    have0 = part.stat().st_size if part.exists() else 0
    need_space(snap_dir, size - have0 + (64 << 20), f"downloading {name}")
    prog = Progress(f"download {name}", size)
    url = f"{API}/repos/{repo()}/releases/assets/{asset['id']}"
    _retry(lambda: _fetch_into(url, token, part, size, prog))
    prog.done()
    return part


def _fetch_into(url: str, token: str, part: Path, size: int, prog: Progress) -> None:
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        _drop(part)
        have = 0
    if have == size:
        return
    headers = {"Accept": "application/octet-stream"}
    if have:
        headers["Range"] = f"bytes={have}-"
    try:
        resp = _open(url, token, headers)
    except urllib.error.HTTPError as e:
        if e.code == 416:  # the part is no use: start over
            _drop(part)
            raise OSError("range refused") from None
        raise
    with resp:
        if resp.status != 206:  # no Range support: it sends the whole file
            have = 0
        with part.open("ab" if have else "wb") as f:
            while chunk := resp.read(CHUNK):
                f.write(chunk)
                have += len(chunk)
                prog.update(have)
    if have != size:
        raise OSError("short download")


def verify(path: Path, *want: str) -> None:
    """sha256 must equal every non-empty `want`; on mismatch the file is deleted."""
    want = tuple(w for w in want if w)
    if not want:
        print(f"warning: no checksum published for {path.name.removesuffix('.part')}, not verified")
        return
    got = sha256_file(path, f"verify {path.name.removesuffix('.part')}")
    if any(got != w for w in want):
        _drop(path)
        raise SyncError(f"Checksum mismatch for {path.name.removesuffix('.part')}: the download was "
                        "deleted and nothing was changed. Run again.")


# ---- unpack and swap -------------------------------------------------------

def unpack(gz: Path, dest: Path) -> None:
    """gunzip to dest and check it is a sound database with prices. dest is
    removed on any failure."""
    need_space(dest.parent, int(unpacked_size(gz) * 1.02) + (64 << 20), f"unpacking {gz.name}")
    total = unpacked_size(gz)
    prog = Progress(f"unpack {gz.name}", total)
    try:
        with gzip.open(gz, "rb") as src, dest.open("wb") as out:
            done = 0
            while chunk := src.read(CHUNK):
                out.write(chunk)
                done += len(chunk)
                prog.update(done)
        prog.done()
        check_db(dest)
    except BaseException:
        _drop(dest)
        raise


def check_db(path: Path) -> None:
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            ok = con.execute("PRAGMA quick_check").fetchone()
            if not ok or ok[0] != "ok":
                raise SyncError(f"The unpacked database failed PRAGMA quick_check ({ok and ok[0]}).")
            if not con.execute("SELECT EXISTS (SELECT 1 FROM prices)").fetchone()[0]:
                raise SyncError("The unpacked database has an empty prices table.")
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        raise SyncError(f"The unpacked file is not a usable database ({e}).") from None


def swap_in(new: Path, db: Path) -> None:
    os.replace(new, db)  # atomic: a reader of the old file keeps its inode
    for ext in ("-wal", "-shm"):
        _drop(db.with_name(db.name + ext))


# ---- state -----------------------------------------------------------------

def _state_path(db: Path) -> Path:
    return db.parent / "sync.json"


def read_state(db: Path) -> dict:
    try:
        return json.loads(_state_path(db).read_text())
    except (OSError, ValueError):
        return {}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_state(db: Path, state: dict) -> None:
    p = _state_path(db)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    os.replace(tmp, p)


def status(settings) -> dict:
    """What was last synced; works offline and with no database."""
    db = Path(settings.db_path)
    st = read_state(db)
    out = {"synced_at": st.get("synced_at"), "digest": st.get("digest"), "snapshot": None,
           "db_size": db.stat().st_size if db.exists() else None}
    if db.exists():
        try:
            from . import data
            out["snapshot"] = data.snapshot(db)[0]
        except sqlite3.Error:
            pass
    return out


def pinned_path(baseline: dict, root: Path) -> Path:
    """Where the snapshot a baseline names is (or will be) unpacked."""
    name = baseline["snapshot"]["asset"]
    return Path(root) / "data" / "snapshots" / name.removesuffix(".gz")


@contextlib.contextmanager
def lock(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / "sync.lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SyncError("Another sync is already running.") from None
        yield


# ---- commands --------------------------------------------------------------

def _fetch_verified(asset: dict, token: str, snap_dir: Path, *extra: str) -> Path:
    """The verified gz as snap_dir/<name>; reuses one left by an earlier run."""
    final = snap_dir / asset["name"]
    want = (asset_digest(asset), *extra)
    if final.exists():
        try:
            verify(final, *want)
            return final
        except SyncError:
            pass
    part = download(asset, token, snap_dir)
    verify(part, *want)
    os.replace(part, final)
    _drop(snap_dir / f"{asset['name']}.part.digest")
    return final


def _is_current(settings, asset: dict) -> bool:
    db = Path(settings.db_path)
    key = asset_digest(asset)
    return bool(key) and db.exists() and read_state(db).get("digest") == key


def sync_main(settings, token: str, release: dict, force: bool) -> int:
    db = Path(settings.db_path)
    asset = find_asset(release, ASSET, ASSET + ".new")
    if asset is None:
        raise SyncError(f"The `{TAG}` release has no {ASSET} (nor {ASSET}.new).")
    if not force and _is_current(settings, asset):
        print(f"{db.name} is already current ({asset['updated_at']}, {asset['size'] / 1e6:,.0f} MB). Use --force to redownload.")
        return 0
    snap_dir = db.parent / "snapshots"
    t0 = time.time()
    gz = _fetch_verified(asset, token, snap_dir)
    new = db.with_name(db.name + ".new")
    unpack(gz, new)
    swap_in(new, db)
    _drop(gz)
    from . import data
    _write_state(db, {"asset": asset["name"], "digest": asset_digest(asset), "updated_at": asset["updated_at"],
                      "synced_at": _now(), "snapshot": data.snapshot(db)[0]})
    print(f"synced {db} ({db.stat().st_size / 1e9:.2f} GB) in {time.time() - t0:.0f}s")
    return 0


def sync_pinned(settings, token: str, release: dict) -> int:
    root, snap_dir, rc, seen = Path(settings.root), Path(settings.db_path).parent / "snapshots", 0, set()
    for path in sorted((Path(__file__).resolve().parent.parent / "baselines").glob("*.json")):
        base = json.loads(path.read_text())
        want, name = base["snapshot"].get("gz_sha256", ""), base["snapshot"]["asset"]
        dest = pinned_path(base, root)
        if name in seen or dest.exists():
            print(f"pinned {dest.name}: already there")
            continue
        seen.add(name)
        asset = find_asset(release, name)
        if asset is None:
            print(f"error: the release has no {name} (needed by {path.name})", file=sys.stderr)
            rc = 1
            continue
        try:
            gz = _fetch_verified(asset, token, snap_dir, want)
            tmp = dest.with_name(dest.name + ".tmp")
            unpack(gz, tmp)
            os.replace(tmp, dest)
            _drop(gz)
            print(f"pinned {dest.name}: ready")
        except SyncError as e:
            print(f"error: {name}: {e}", file=sys.stderr)
            rc = 1
    return rc


def check(settings, release: dict) -> int:
    asset = find_asset(release, ASSET, ASSET + ".new")
    if asset is None:
        print(f"The `{TAG}` release has no {ASSET}.")
        return 1
    info = f"{asset['size'] / 1e6:,.0f} MB, updated {asset['updated_at']}"
    if _is_current(settings, asset):
        print(f"Up to date ({info}).")
    else:
        print(f"A newer copy is available ({info}). Run: python -m radar_backtest.sync")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="radar_backtest.sync", description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(Path(__file__).resolve().parent.parent.parent / "radar.toml"))
    ap.add_argument("--check", action="store_true", help="say whether a newer copy exists; download nothing")
    ap.add_argument("--force", action="store_true", help="download even if already current")
    ap.add_argument("--pinned", action="store_true", help="fetch the snapshots the baselines pin (only these)")
    ap.add_argument("--all", action="store_true", help="the latest database and the pinned snapshots")
    args = ap.parse_args(argv)
    settings = config.load(args.config)
    try:
        token = find_token()
        release = fetch_release(token)
        if args.check:
            return check(settings, release)
        with lock(Path(settings.db_path).parent):
            rc = 0
            if args.pinned or args.all:
                rc = sync_pinned(settings, token, release)
            if args.all or not args.pinned:
                rc = sync_main(settings, token, release, args.force) or rc
            return rc
    except SyncError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
