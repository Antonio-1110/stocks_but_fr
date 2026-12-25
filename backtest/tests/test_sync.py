"""radar_backtest.sync against a local HTTP server standing in for GitHub (no network)."""

from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from radar_backtest import config, sync

TOKEN = "ghp_SECRETTOKEN123"


def make_db(path: Path, rows: int = 3) -> bytes:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE prices (ticker TEXT, date TEXT, close REAL)")
    con.executemany("INSERT INTO prices VALUES ('2330', ?, 1.0)", [(f"2026-01-{i + 1:02d}",) for i in range(rows)])
    con.commit()
    con.close()
    return path.read_bytes()


class Server:
    """api on 127.0.0.1, storage on localhost (a different host, like GitHub's)."""

    def __init__(self):
        self.blobs: dict[int, bytes] = {}
        self.assets: list[dict] = []
        self.auth_seen: list[tuple[str, str | None]] = []
        self.ranges: list[str | None] = []
        self.cut_first = False   # first blob response dies half way
        self.ignore_range = False
        self.cuts = 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.auth_seen.append((self.headers.get("Host", "").split(":")[0], self.headers.get("Authorization")))
                if "/repos/bad/" in self.path:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif self.path.endswith("/releases/tags/data"):
                    body = json.dumps({"assets": outer.assets}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif "/releases/assets/" in self.path:
                    self.send_response(302)
                    self.send_header("Location", f"http://localhost:{outer.port}/blob/{self.path.rsplit('/', 1)[1]}")
                    self.end_headers()
                elif self.path.startswith("/blob/"):
                    blob = outer.blobs[int(self.path.rsplit("/", 1)[1])]
                    rng = self.headers.get("Range")
                    outer.ranges.append(rng)
                    start = int(rng.split("=")[1].rstrip("-")) if rng and not outer.ignore_range else 0
                    self.send_response(206 if start else 200)
                    self.send_header("Content-Length", str(len(blob) - start))
                    self.end_headers()
                    data = blob[start:]
                    if outer.cut_first and outer.cuts == 0:
                        outer.cuts += 1
                        self.wfile.write(data[: len(data) // 2])
                        self.wfile.flush()
                        self.close_connection = True
                        return
                    self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def add(self, name: str, blob: bytes, id: int, digest: str | None = "auto") -> dict:
        self.blobs[id] = blob
        d = f"sha256:{hashlib.sha256(blob).hexdigest()}" if digest == "auto" else digest
        a = {"id": id, "name": name, "size": len(blob), "updated_at": "2026-12-25T10:00:00Z", "digest": d}
        self.assets.append(a)
        return a


@pytest.fixture
def env(tmp_path, monkeypatch):
    srv = Server()
    monkeypatch.setattr(sync, "API", f"http://127.0.0.1:{srv.port}")
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    monkeypatch.setenv("DATA_REPO", "o/r")
    toml = Path(config.__file__).resolve().parent.parent.parent / "radar.toml"
    (tmp_path / "radar.toml").write_text(toml.read_text())
    (tmp_path / "data").mkdir()
    settings = config.load(tmp_path / "radar.toml")
    yield srv, settings, tmp_path
    srv.httpd.shutdown()


def gz_of(tmp_path: Path, rows: int = 3) -> bytes:
    raw = make_db(tmp_path / "src.db", rows)
    (tmp_path / "src.db").unlink()
    return gzip.compress(raw)


def run(tmp_path, *args) -> int:
    return sync.main(["--config", str(tmp_path / "radar.toml"), *args])


def test_download_swaps_in_and_records_state(env, capsys):
    srv, settings, tmp = env
    srv.add("radar.db.gz", gz_of(tmp), 1)
    assert run(tmp) == 0
    con = sqlite3.connect(settings.db_path)
    assert con.execute("SELECT count(*) FROM prices").fetchone()[0] == 3
    st = json.loads((tmp / "data" / "sync.json").read_text())
    assert st["asset"] == "radar.db.gz" and st["digest"].startswith("") and st["synced_at"]
    assert not list((tmp / "data" / "snapshots").glob("*.gz"))
    assert sync.status(settings)["digest"] == st["digest"]
    assert sync.status(settings)["db_size"] > 0


def test_token_not_sent_to_storage_host_and_never_printed(env, capsys):
    srv, settings, tmp = env
    srv.add("radar.db.gz", gz_of(tmp), 1)
    run(tmp)
    seen = dict(srv.auth_seen)
    assert seen["127.0.0.1"] == f"Bearer {TOKEN}"
    assert seen["localhost"] is None
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err


def test_falls_back_to_dot_new_asset(env):
    srv, settings, tmp = env
    srv.add("radar.db.gz.new", gz_of(tmp), 2)
    assert run(tmp) == 0 and settings.db_path.exists()


def test_skip_when_current_and_force(env, capsys):
    srv, settings, tmp = env
    srv.add("radar.db.gz", gz_of(tmp), 1)
    run(tmp)
    srv.ranges.clear()
    n = len(srv.auth_seen)
    run(tmp)
    assert "already current" in capsys.readouterr().out
    assert not any("/blob/" in str(r) for r in srv.ranges) and len(srv.auth_seen) == n + 1  # release lookup only
    assert run(tmp, "--force") == 0
    assert len(srv.ranges) == 1
    settings.db_path.unlink()  # db missing: never skip
    assert run(tmp) == 0 and settings.db_path.exists()


def test_check_downloads_nothing(env, capsys):
    srv, settings, tmp = env
    srv.add("radar.db.gz", gz_of(tmp), 1)
    assert run(tmp, "--check") == 0
    assert "newer copy" in capsys.readouterr().out
    assert not settings.db_path.exists() and not srv.ranges


def test_resume_after_cut_connection(env):
    srv, settings, tmp = env
    srv.add("radar.db.gz", gz_of(tmp, rows=5000), 1)
    srv.cut_first = True
    assert run(tmp) == 0
    assert srv.cuts == 1 and srv.ranges[0] is None and srv.ranges[1].startswith("bytes=")
    assert sqlite3.connect(settings.db_path).execute("SELECT count(*) FROM prices").fetchone()[0] == 5000


def test_resume_from_existing_part_same_digest_only(env):
    srv, settings, tmp = env
    blob = gz_of(tmp)
    a = srv.add("radar.db.gz", blob, 1)
    snaps = tmp / "data" / "snapshots"
    snaps.mkdir()
    (snaps / "radar.db.gz.part").write_bytes(blob[:50])
    (snaps / "radar.db.gz.part.digest").write_text(sync.asset_digest(a))
    assert run(tmp) == 0
    assert srv.ranges == ["bytes=50-"]
    # a part of another digest is discarded
    settings.db_path.unlink()
    (snaps / "radar.db.gz.part").write_bytes(b"junk")
    (snaps / "radar.db.gz.part.digest").write_text("other")
    srv.ranges.clear()
    assert run(tmp) == 0 and srv.ranges == [None]


def test_server_ignoring_range_falls_back_to_full(env):
    srv, settings, tmp = env
    blob = gz_of(tmp)
    a = srv.add("radar.db.gz", blob, 1)
    srv.ignore_range = True
    snaps = tmp / "data" / "snapshots"
    snaps.mkdir()
    (snaps / "radar.db.gz.part").write_bytes(blob[:50])
    (snaps / "radar.db.gz.part.digest").write_text(sync.asset_digest(a))
    assert run(tmp) == 0 and settings.db_path.exists()


def test_checksum_mismatch_leaves_old_db(env, capsys):
    srv, settings, tmp = env
    old = make_db(settings.db_path, rows=1)
    srv.add("radar.db.gz", gz_of(tmp), 1, digest="sha256:" + "0" * 64)
    assert run(tmp) == 1
    assert "Checksum mismatch" in capsys.readouterr().err
    assert settings.db_path.read_bytes() == old
    assert not list((tmp / "data" / "snapshots").glob("*.part"))


def test_bad_database_leaves_old_db(env):
    srv, settings, tmp = env
    old = make_db(settings.db_path, rows=1)
    srv.add("radar.db.gz", gzip.compress(b"not a database" * 100), 1)
    assert run(tmp) == 1
    assert settings.db_path.read_bytes() == old
    assert not settings.db_path.with_name("radar.db.new").exists()


def test_atomic_swap_keeps_open_reader(tmp_path):
    db, new = tmp_path / "radar.db", tmp_path / "radar.db.new"
    make_db(db, rows=1)
    make_db(new, rows=4)
    (tmp_path / "radar.db-wal").write_bytes(b"stale")
    reader = sqlite3.connect(db)
    reader.execute("SELECT 1 FROM prices").fetchall()
    sync.swap_in(new, db)
    assert reader.execute("SELECT count(*) FROM prices").fetchone()[0] == 1
    assert sqlite3.connect(db).execute("SELECT count(*) FROM prices").fetchone()[0] == 4
    assert not (tmp_path / "radar.db-wal").exists() and not new.exists()


def test_disk_space_error(env, monkeypatch, capsys):
    srv, settings, tmp = env
    srv.add("radar.db.gz", gz_of(tmp), 1)
    monkeypatch.setattr(sync, "free_bytes", lambda p: 1000)
    assert run(tmp) == 1
    assert "Not enough disk space" in capsys.readouterr().err
    assert not settings.db_path.exists()


def test_no_token_message(env, monkeypatch, capsys):
    srv, settings, tmp = env
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(sync, "_from_gh", lambda: "")
    monkeypatch.setattr(sync, "_from_git", lambda: "")
    assert run(tmp) == 1
    assert "gh auth login" in capsys.readouterr().err


def test_git_credential_parsed(monkeypatch):
    monkeypatch.setattr(sync, "_run", lambda cmd, stdin=None: "protocol=https\nhost=github.com\nusername=x\npassword=abc\n")
    assert sync._from_git() == "abc"


def test_http_error_hides_token_and_url(env, monkeypatch, capsys):
    srv, settings, tmp = env
    monkeypatch.setenv("DATA_REPO", "bad")
    assert run(tmp) == 1
    err = capsys.readouterr().err
    assert "404" in err and TOKEN not in err


def baseline(asset: str, sha: str) -> dict:
    return {"snapshot": {"asset": asset, "gz_sha256": sha}}


def test_pinned_path(tmp_path):
    assert sync.pinned_path(baseline("radar-2026-10-15.db.gz", "x"), tmp_path) == \
        tmp_path / "data" / "snapshots" / "radar-2026-10-15.db"


def test_pinned_double_digest(env, monkeypatch):
    srv, settings, tmp = env
    blob = gz_of(tmp)
    srv.add("radar-2026-10-15.db.gz", blob, 7)
    bdir = tmp / "baselines"
    bdir.mkdir()
    good = hashlib.sha256(blob).hexdigest()
    (bdir / "a.json").write_text(json.dumps(baseline("radar-2026-10-15.db.gz", good)))
    (bdir / "b.json").write_text(json.dumps(baseline("radar-2026-10-15.db.gz", good)))  # same asset twice
    monkeypatch.setattr(sync, "__file__", str(tmp / "radar_backtest" / "sync.py"))
    release = sync.fetch_release(TOKEN)
    assert sync.sync_pinned(settings, TOKEN, release) == 0
    dest = tmp / "data" / "snapshots" / "radar-2026-10-15.db"
    assert dest.exists() and len([r for r in srv.ranges]) == 1
    assert sync.sync_pinned(settings, TOKEN, release) == 0  # already there: nothing fetched
    assert len(srv.ranges) == 1
    # json digest disagrees with the file: rejected
    dest.unlink()
    (bdir / "a.json").write_text(json.dumps(baseline("radar-2026-10-15.db.gz", "0" * 64)))
    (bdir / "b.json").unlink()
    assert sync.sync_pinned(settings, TOKEN, release) == 1
    assert not dest.exists()
