"""radar_backtest.backup against test_sync's local stand-in for GitHub (no network)."""

from __future__ import annotations

import base64
import datetime as dt
import gzip
import json
import sqlite3

import pytest

from radar_backtest import backup, sync

from .test_sync import TOKEN, env, gz_of  # noqa: F401 - env is a fixture

NOW = dt.datetime(2026, 12, 26, 9, 0)


def state_gz(tmp, rows=1) -> bytes:
    p = tmp / "st.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE paper_portfolios (name TEXT)")
    con.executemany("INSERT INTO paper_portfolios VALUES (?)", [(str(i),) for i in range(rows)])
    con.commit()
    con.close()
    raw = p.read_bytes()
    p.unlink()
    return gzip.compress(raw)


@pytest.fixture
def box(env, monkeypatch):  # noqa: F811
    srv, _, tmp = env
    monkeypatch.setattr(backup, "STATE_DIR", tmp / "xdg-state")
    monkeypatch.setattr(backup, "CONFIG_DIR", tmp / "xdg-config")
    monkeypatch.setattr(backup, "LOW_SPACE", 0)
    srv.add("state.db.gz", state_gz(tmp), 1)
    srv.add("radar.db.gz", gz_of(tmp), 2)
    store = tmp / "store"
    store.mkdir()
    sent = []

    def go(now=NOW, ok=True, **kw):
        def send(report):
            sent.append(report)
            if not ok:
                raise sync.SyncError("no network")
        return backup.run(store, now, send=send, **kw)
    return srv, tmp, store, sent, go


def replace(srv, name, blob, id):
    srv.assets[:] = [a for a in srv.assets if a["name"] != name]
    srv.add(name, blob, id)


def names(store):
    return sorted(str(p.relative_to(store)) for p in store.rglob("*") if p.is_file() and p.suffix != ".lock")


def test_first_run_copies_both_then_nothing_is_due(box, capsys):
    srv, _, store, sent, go = box
    assert go() == 0
    assert names(store) == ["backups.json", "market/radar-2026-12-26.db.gz", "state/state-2026-12-26.db.gz"]
    assert (store / "state/state-2026-12-26.db.gz").read_bytes() == srv.blobs[1]
    calls = len(srv.auth_seen)
    assert go(NOW + dt.timedelta(hours=1)) == 0
    assert len(srv.auth_seen) == calls  # no request at all
    assert backup.verify_all(store) == 0
    assert [x["status"] for x in sent] == ["ok"] and sent[0]["last_state_copy"] == "2026-12-26"
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err


def test_state_daily_market_weekly_and_old_copies_stay(box):
    srv, tmp, store, _, go = box
    go()
    replace(srv, "state.db.gz", state_gz(tmp, 2), 3)
    replace(srv, "radar.db.gz", gz_of(tmp, 5), 4)
    go(NOW + dt.timedelta(days=1))
    assert "state/state-2026-12-27.db.gz" in names(store) and "market/radar-2026-12-27.db.gz" not in names(store)
    go(NOW + dt.timedelta(days=9))  # off for a week: caught up at once
    assert "market/radar-2027-01-04.db.gz" in names(store)
    assert {"market/radar-2026-12-26.db.gz", "state/state-2026-12-26.db.gz"} <= set(names(store))


def test_unchanged_asset_is_not_stored_twice(box):
    _, _, store, _, go = box
    go()
    before = names(store)
    assert go(NOW + dt.timedelta(days=1)) == 0
    assert names(store) == before
    assert not backup.due(backup.read_log(store), backup.KINDS[0], store, NOW.date() + dt.timedelta(days=1))


def test_forced_second_copy_of_a_day_keeps_the_first(box):
    srv, tmp, store, _, go = box
    go()
    replace(srv, "state.db.gz", state_gz(tmp, 2), 3)
    go(force=True)
    assert {"state/state-2026-12-26.db.gz", "state/state-2026-12-26-2.db.gz"} <= set(names(store))


@pytest.mark.parametrize("blob", ["empty", "garbage"])
def test_bad_state_is_not_kept_but_market_is(box, blob):
    srv, tmp, store, _, go = box
    replace(srv, "state.db.gz", state_gz(tmp, 0) if blob == "empty" else gzip.compress(b"nope" * 500), 3)
    assert go() == 1
    assert not list(store.glob("state/state-*")) and (store / "market/radar-2026-12-26.db.gz").exists()
    assert not list(store.rglob("*.check"))


def test_wrong_checksum_is_not_kept(box):
    srv, _, store, _, go = box
    srv.assets[0]["digest"] = "sha256:" + "0" * 64
    assert go() == 1
    assert not list(store.glob("state/*.db.gz"))


def test_lasting_failure_is_reported_once_a_day_then_recovery(box):
    srv, _, store, sent, go = box
    good, srv.assets[:] = list(srv.assets), []
    go(NOW)
    go(NOW + dt.timedelta(minutes=5))
    go(NOW + dt.timedelta(minutes=10))
    assert sent == []  # three tries, but too soon
    go(NOW + dt.timedelta(hours=3))
    go(NOW + dt.timedelta(hours=4))
    since = NOW.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert len(sent) == 1 and sent[0]["status"] == "failing" and sent[0]["since"] == since
    go(NOW + dt.timedelta(days=1))
    assert len(sent) == 2
    srv.assets[:] = good
    assert go(NOW + dt.timedelta(days=1, hours=1)) == 0
    assert sent[-1]["status"] == "ok" and "failing" not in backup.read_state()


def test_check_in_daily_and_again_if_it_did_not_get_through(box):
    _, _, _, sent, go = box
    assert go(ok=False) == 0  # the backup itself is fine
    go(NOW + dt.timedelta(hours=1))
    go(NOW + dt.timedelta(hours=2))
    assert len(sent) == 2
    go(NOW + dt.timedelta(days=1))
    assert len(sent) == 3


def test_a_run_that_finds_another_running_says_nothing(box):
    import fcntl
    _, _, store, sent, go = box
    with (store / "backup.lock").open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert go() == 0
    assert sent == [] and backup.read_state() == {}


@pytest.mark.parametrize("exists", [False, True])
def test_check_in_writes_one_file(monkeypatch, exists):
    calls = []

    def api(method, path, token, body=None):
        calls.append((method, path, body))
        return {"sha": "abc"} if method == "GET" and exists else None
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    monkeypatch.setenv("DATA_REPO", "o/r")
    monkeypatch.setattr(backup, "_api", api)
    backup.check_in({"status": "ok", "at": "x"})
    (_, p1, _), (method, p2, body) = calls
    assert method == "PUT" and p1 == p2 == "repos/o/r/contents/laptop/backup.json"
    assert body.get("sha") == ("abc" if exists else None)
    assert json.loads(base64.b64decode(body["content"]))["status"] == "ok"


def test_missing_disk_writes_nothing_and_is_told(box):
    _, _, store, sent, go = box
    (store).rmdir()
    for h in (0, 1, 3):
        assert go(NOW + dt.timedelta(hours=h)) == 1
    assert not store.exists() and "mounted" in sent[0]["error"]


def test_damaged_log_is_not_replaced(box):
    _, _, store, _, go = box
    (store / "backups.json").write_text("{oops")
    assert go() == 1
    assert (store / "backups.json").read_text() == "{oops"


def test_verify_finds_a_damaged_copy(box):
    _, _, store, _, go = box
    go()
    p = store / "state/state-2026-12-26.db.gz"
    p.chmod(0o600)
    p.write_bytes(b"x" + p.read_bytes()[1:])
    assert backup.verify_all(store) == 1


def test_api_errors_never_show_the_token(env):  # noqa: F811
    with pytest.raises(sync.SyncError) as e:
        backup._api("PUT", "repos/bad/r/contents/x", TOKEN, {})
    assert TOKEN not in str(e.value)
    assert backup._api("GET", "repos/bad/r/contents/x", TOKEN) is None  # 404


def test_installed_store_reads_back_from_the_unit(box, tmp_path):
    d = backup.CONFIG_DIR / "systemd" / "user"
    d.mkdir(parents=True)
    want = tmp_path / "my disk 100%"
    (d / "stocks-backup.service").write_text(backup.units(want)["stocks-backup.service"])
    assert backup.installed_store() == want
