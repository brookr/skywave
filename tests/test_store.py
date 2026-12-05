"""The SQLite database (store.py): set-up, the one-time import of the old JSON-lines logbook, privacy, damage."""
import json
import os
import sqlite3
import stat
import threading
from datetime import datetime, timezone

import pytest

from skywave_center import progress, store

T0 = datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)


def ev(i, kind="saw", **more):
    return {"id": f"e{i}", "t": f"2026-11-{10 + i:02d}T12:00:00+00:00", "kind": kind} | more


def write_jsonl(path, lines):
    path.write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines))


def test_a_new_database_is_set_up_private_and_in_wal_mode(tmp_path):
    path = tmp_path / "data" / "skywave.db"
    log = progress.Log(path)
    log.add("saw", T0, what="apod")
    s = log._store
    assert s.version() == len(store.MIGRATIONS) == 1
    db = s.db()
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.execute("PRAGMA synchronous").fetchone()[0] == 2          # FULL: a catch is on the card before "Logged!"
    assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    for f in (path, path.with_name("skywave.db-wal"), path.with_name("skywave.db-shm")):
        assert stat.S_IMODE(f.stat().st_mode) == 0o600, f.name          # the -wal file holds the newest catches


def test_the_old_logbook_is_imported_then_kept_aside(tmp_path):
    legacy = tmp_path / "logbook.jsonl"
    write_jsonl(legacy, [ev(1), ev(2, "catch", counter="moonspotting", key="2026-11-12"),
                         '{"id": "cut", "kind": "catch", "coun',               # power lost mid-write
                         ev(3, "teleport"), ev(1), "", ev(4, "seen")])            # an unknown kind; e1 twice
    log = progress.Log(tmp_path / "skywave.db", legacy=legacy)
    assert [e["id"] for e in log.events()] == ["e1", "e2", "e4"]
    assert not legacy.exists() and (tmp_path / "logbook.jsonl.imported").exists()
    log.add("saw", T0, what="calendar")
    write_jsonl(legacy, [ev(9), ev(1)])                             # put back later: what's new goes in ahead
    again = progress.Log(tmp_path / "skywave.db", legacy=legacy)
    assert [e["id"] for e in again.events()][:4] == ["e9", "e1", "e2", "e4"] and len(again.events()) == 5
    assert not legacy.exists()


def test_an_unreadable_old_logbook_is_left_for_next_time(tmp_path, capsys):
    legacy = tmp_path / "logbook.jsonl"
    write_jsonl(legacy, [ev(1)])
    legacy.chmod(0)
    try:
        log = progress.Log(tmp_path / "skywave.db", legacy=legacy)
        assert log.events() == []
        assert legacy.exists() and not (tmp_path / "logbook.jsonl.imported").exists()
        assert "PermissionError" in capsys.readouterr().err
        log.add("saw", T0)
    finally:
        legacy.chmod(0o600)
    later = progress.Log(tmp_path / "skywave.db", legacy=legacy)        # the next start, once it's readable
    assert [e["id"] for e in later.events()][0] == "e1" and not legacy.exists()


def test_no_old_logbook_is_fine(tmp_path):
    log = progress.Log(tmp_path / "skywave.db", legacy=tmp_path / "logbook.jsonl")
    assert log.events() == [] and not (tmp_path / "logbook.jsonl.imported").exists()
    with pytest.raises(FileNotFoundError):
        store.read_jsonl(tmp_path / "missing.jsonl")


def test_the_live_log_imports_from_the_data_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(progress, "DATA_DIR", tmp_path)
    write_jsonl(tmp_path / "logbook.jsonl", [ev(1)])
    assert [e["id"] for e in progress.default_log(demo=False).events()] == ["e1"]


def test_a_failed_migration_changes_nothing(tmp_path, monkeypatch):
    legacy = tmp_path / "logbook.jsonl"
    write_jsonl(legacy, [ev(1)])

    def broken(db, s):
        store._v1_events(db, s)
        raise RuntimeError("half way")
    monkeypatch.setattr(store, "MIGRATIONS", [broken])
    s = store.Store(tmp_path / "skywave.db", legacy)
    with pytest.raises(RuntimeError):
        s.db()
    assert legacy.exists()                                           # not imported: the migration didn't finish
    monkeypatch.setattr(store, "MIGRATIONS", [store._v1_events])
    s2 = store.Store(tmp_path / "skywave.db", legacy)
    assert s2.version() == 1                                         # version 0 was kept, so it ran again, whole
    assert [r[0] for r in s2.db().execute("SELECT id FROM events")] == ["e1"]


def test_a_newer_migration_runs_on_an_older_database(tmp_path, monkeypatch):
    progress.Log(tmp_path / "skywave.db").add("saw", T0, what="apod")
    ran = []
    monkeypatch.setattr(store, "MIGRATIONS", [store._v1_events, lambda db, s: ran.append(db.execute("CREATE TABLE later (x)"))])
    s = store.Store(tmp_path / "skywave.db")
    assert s.version() == 2 and len(ran) == 1
    assert s.db().execute("SELECT count(*) FROM events").fetchone()[0] == 1


def test_a_damaged_database_is_set_aside_and_a_fresh_one_started(tmp_path, capsys):
    path = tmp_path / "skywave.db"
    path.write_bytes(b"this is not a database, it is a power cut" * 200)
    log = progress.Log(path)
    log.add("saw", T0, what="apod")
    assert len(log.events()) == 1
    aside = tmp_path / "skywave.db.damaged-1"
    assert aside.read_bytes().startswith(b"this is not a database")       # kept for a grown-up or a helper
    assert "DatabaseError" in capsys.readouterr().err
    path2 = tmp_path / "two.db"
    path2.write_bytes(b"x" * 4096)
    (tmp_path / "two.db.damaged-1").write_text("an older one")
    progress.Log(path2).add("saw", T0)
    assert (tmp_path / "two.db.damaged-2").exists() and (tmp_path / "two.db.damaged-1").read_text() == "an older one"


def test_a_corrupt_page_is_caught_by_the_check(tmp_path, monkeypatch):
    path = tmp_path / "skywave.db"
    log = progress.Log(path)
    log.add("saw", T0)
    log._store.close()
    real = sqlite3.connect

    class Checked:
        def __init__(self, db):
            self.db = db

        def execute(self, sql, *a):
            if sql == "PRAGMA quick_check":
                return self.db.execute("SELECT 'row 3 missing from index'")
            return self.db.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(self.db, name)
    calls = []
    monkeypatch.setattr(store.sqlite3, "connect", lambda *a, **k: calls.append(1) or (Checked(real(*a, **k)) if len(calls) == 1 else real(*a, **k)))
    s = store.Store(path)
    s.db()
    assert (tmp_path / "skywave.db.damaged-1").exists() and s.version() == 1


def test_busy_or_locked_is_never_mistaken_for_damage(tmp_path, monkeypatch):
    path = tmp_path / "skywave.db"
    progress.Log(path).add("saw", T0)

    def busy(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(store.sqlite3, "connect", busy)
    with pytest.raises(sqlite3.OperationalError):
        store.Store(path).db()
    assert not (tmp_path / "skywave.db.damaged-1").exists()


def test_a_read_that_fails_is_an_error_not_an_empty_logbook(tmp_path, monkeypatch):
    log = progress.Log(tmp_path / "skywave.db")
    log.add("saw", T0)

    def gone():
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(log._store, "changed", gone)
    with pytest.raises(sqlite3.OperationalError):
        log.events()


def test_a_restore_never_touches_what_this_version_cant_read(tmp_path):
    """A newer version's events (after a downgrade) or a damaged row stay exactly as they were."""
    path = tmp_path / "skywave.db"
    log = progress.Log(path)
    a = log.add("saw", T0, what="apod")
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO events (id, body) VALUES ('r', ?)", (json.dumps({"id": "r", "t": "2026-11-28T00:00:00+00:00", "kind": "radio"}),))
        db.execute("INSERT INTO events (id, body) VALUES ('x', '{not json')")
    assert log.merge_in([ev(1), a]) == 1
    with sqlite3.connect(path) as db:
        assert [r[0] for r in db.execute("SELECT id FROM events ORDER BY seq")] == ["e1", a["id"], "r", "x"]


def test_a_failed_restore_adds_nothing(tmp_path, monkeypatch):
    log = progress.Log(tmp_path / "skywave.db")
    a = log.add("saw", T0)
    monkeypatch.setattr(store, "dumps", lambda e: (_ for _ in ()).throw(ValueError("half way")))
    with pytest.raises(ValueError):
        log.merge_in([ev(1), ev(2)])
    monkeypatch.undo()
    assert log.events() == [a]
    assert log.merge_in([ev(1)]) == 1


def test_merge_in_waits_for_nobody_and_loses_nothing(tmp_path):
    """A restore while the screen logs: both land, because the restore reads and rewrites in one transaction."""
    path = tmp_path / "skywave.db"
    log = progress.Log(path)
    incoming = [ev(i) for i in range(1, 20)]
    errors = []

    def screen():
        try:
            for _ in range(30):
                progress.Log(path).add("saw", T0, what="apod")         # another connection, like another process
        except Exception as e:                                       # pragma: no cover - only on failure
            errors.append(e)
    th = threading.Thread(target=screen)
    th.start()
    log.merge_in(incoming)
    th.join()
    assert not errors
    got = log.events()
    assert len(got) == 49 and len({e["id"] for e in got}) == 49


def test_changed_moves_for_this_connection_and_others(tmp_path):
    path = tmp_path / "skywave.db"
    a, b = store.Store(path), progress.Log(path)
    first = a.changed()
    b.add("saw", T0)
    assert a.changed() != first
    mid = a.changed()
    a.db().execute("INSERT INTO events (id, body) VALUES ('x', '{}')")
    assert a.changed() != mid
    a.close()
    a.close()                                                         # twice is fine


class FakeDb:
    """Answers journal_mode like SQLite does while another connection is reading a new file."""

    def __init__(self, fails, error="database is locked"):
        self.mode, self.fails, self.error, self.tries = "delete", fails, error, 0

    def execute(self, sql):
        if sql == "PRAGMA journal_mode = WAL":
            self.tries += 1
            if self.tries <= self.fails:
                raise sqlite3.OperationalError(self.error)
            self.mode = "wal"
        return self

    def fetchone(self):
        return (self.mode,)


def test_the_wal_switch_waits_out_a_reader():
    db = FakeDb(fails=3)
    store.Store._wal(db)
    assert db.mode == "wal" and db.tries == 4


def test_the_wal_switch_gives_up_in_the_end():
    db = FakeDb(fails=10**6)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        store.Store._wal(db, wait=0.05)
    assert 1 < db.tries < 1000


def test_the_wal_switch_doesnt_retry_other_errors():
    db = FakeDb(fails=1, error="disk I/O error")
    with pytest.raises(sqlite3.OperationalError, match="disk"):
        store.Store._wal(db)
    assert db.tries == 1


def test_an_already_wal_file_isnt_switched_again():
    db = FakeDb(fails=10**6)
    db.mode = "wal"
    store.Store._wal(db)
    assert db.tries == 0


# ---------- where restored events go ----------

def ids(order):
    return [o["id"] if isinstance(o, dict) else o for o in order]


def test_overlapping_backups_keep_a_catch_with_its_explorer():
    """Monday's backup ends with "new explorer"; Tuesday's has it, then the new explorer's first catch. Restoring
    both must leave the catch after the marker, or it would count for the explorer before."""
    monday = [ev(1), ev(2, "explorer")]
    tuesday = monday + [ev(3)]
    first = ids(store.placed(["now"], monday))
    assert first == ["e1", "e2", "now"]
    assert ids(store.placed(first, tuesday)) == ["e1", "e2", "e3", "now"]


def test_a_new_event_goes_just_before_the_one_it_came_before():
    assert ids(store.placed(["x", "e5", "y"], [ev(4), ev(5)])) == ["x", "e4", "e5", "y"]
    assert ids(store.placed(["x", "e5"], [ev(5), ev(6), ev(7)])) == ["x", "e5", "e6", "e7"]
    assert ids(store.placed([], [ev(1), ev(2), ev(1)])) == ["e1", "e2"]                # twice in a backup: once
    assert ids(store.placed(["e1", "e2"], [ev(2), ev(1)])) == ["e1", "e2"]             # what's here never moves


def test_a_restore_after_a_downgrade_keeps_the_newer_versions_events(tmp_path):
    log = progress.Log(tmp_path / "skywave.db")
    newer = {"id": "r", "t": "2026-11-28T00:00:00+00:00", "kind": "radio", "freq": 7074}
    assert log.merge_in([ev(1), newer, {"id": "bad", "t": "never", "kind": "radio"}, {"id": "b2", "t": "x", "kind": "saw"}]) == 2
    assert [e["id"] for e in log.events()] == ["e1"]                         # this version reads what it knows
    assert [e["id"] for e in log.everything()] == ["e1", "r"]                # and the backup keeps the rest
    mem = progress.Log(None)
    mem.merge_in([newer, ev(1)])
    assert [e["id"] for e in mem.events()] == ["e1"] and len(mem.everything()) == 2


def test_two_processes_finding_the_same_damage_set_aside_only_the_damaged_file(tmp_path):
    path = tmp_path / "skywave.db"
    path.write_bytes(b"not a database " * 300)
    a, b = store.Store(path), store.Store(path)
    a.db()
    a.db().execute("INSERT INTO events (id, body) VALUES ('kept', '{}')")
    b.db()                                                      # opens the fresh file; nothing more set aside
    assert [r[0] for r in b.db().execute("SELECT id FROM events")] == ["kept"]
    assert sorted(p.name for p in tmp_path.glob("*.damaged-*")) == ["skywave.db.damaged-1"]


def test_a_database_copied_in_readable_to_all_is_made_private_with_its_wal(tmp_path):
    path = tmp_path / "skywave.db"
    progress.Log(path).add("saw", T0)
    for f in tmp_path.glob("skywave.db*"):
        f.chmod(0o644)
    log = progress.Log(path)
    log.add("saw", T0)
    for f in (path, path.with_name("skywave.db-wal"), path.with_name("skywave.db-shm")):
        assert stat.S_IMODE(f.stat().st_mode) == 0o600, f.name


def test_opening_waits_for_another_process_setting_up_or_recovering(tmp_path):
    import fcntl
    path = tmp_path / "skywave.db"
    held = os.open(tmp_path / "skywave.db.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)                                  # another process is in the middle of it
    done = threading.Event()
    th = threading.Thread(target=lambda: (store.Store(path).db(), done.set()))
    th.start()
    assert not done.wait(0.3)
    os.close(held)
    th.join(5)
    assert done.is_set()


def test_the_backup_skips_a_damaged_row(tmp_path):
    log = progress.Log(tmp_path / "skywave.db")
    a = log.add("saw", T0)
    with sqlite3.connect(tmp_path / "skywave.db") as db:
        db.execute("INSERT INTO events (id, body) VALUES ('x', '{not json')")
        db.execute("INSERT INTO events (id, body) VALUES ('y', '[1, 2]')")
    assert log.everything() == [a]


def test_the_lock_file_is_private_and_a_wal_kept_open_is_tightened(tmp_path):
    path = tmp_path / "skywave.db"
    other = progress.Log(path)
    other.add("saw", T0)                                              # stays open: its -wal and -shm stay too
    assert stat.S_IMODE((tmp_path / "skywave.db.lock").stat().st_mode) == 0o600
    for name in ("skywave.db", "skywave.db-wal", "skywave.db-shm"):
        (tmp_path / name).chmod(0o644)
    progress.Log(path).add("saw", T0)
    for name in ("skywave.db", "skywave.db-wal", "skywave.db-shm"):
        assert stat.S_IMODE((tmp_path / name).stat().st_mode) == 0o600, name


def test_the_backup_keeps_good_rows_after_a_damaged_one(tmp_path):
    log = progress.Log(tmp_path / "skywave.db")
    log.events()
    with sqlite3.connect(tmp_path / "skywave.db") as db:
        db.execute("INSERT INTO events (id, body) VALUES ('x', '{not json')")
    a = log.add("saw", T0)
    assert log.everything() == [a]
