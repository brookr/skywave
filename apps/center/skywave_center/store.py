"""Command Center's database: one SQLite file (DATA_DIR/skywave.db) for everything that grows.

Why SQLite (docs/architecture.md): it ships with Python, it's one file, and set up this way a power cut loses at
most the last moment, never the file.

- WAL mode: readers never wait for the writer. busy_timeout covers the moment another process (a mission's
  collector, later) holds the write lock.
- Schema versions live in PRAGMA user_version. Each migration is a small function run once, in order, inside
  its own transaction; a migration that fails leaves the version where it was and changes nothing.
- The file and its -wal/-shm companions are readable by the Pi's user only (the logbook is a child's).
- A file SQLite says is damaged is set aside (skywave.db.damaged-1, -2...) and a fresh one started, so the screen
  keeps working; the grown-up screen's restore puts the logbook back from the USB backup.
"""
from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import threading
import time
import traceback
from pathlib import Path
from typing import Callable


def _v1_events(db: sqlite3.Connection, store: "Store") -> None:
    """The event log: one row per event, in seq order. The whole event is kept as JSON. Rows are only ever
    added, never rewritten, so an event this version can't read (a newer version's) is kept untouched."""
    db.execute("CREATE TABLE events (seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, body TEXT NOT NULL)")


MIGRATIONS: list[Callable[[sqlite3.Connection, "Store"], None]] = [_v1_events]


def dumps(ev: dict) -> str:
    return json.dumps(ev, separators=(",", ":"))


def read_jsonl(path: Path) -> list[dict]:
    """The logbook as Mission 1 first kept it (one JSON object a line), for the import. Half a line from a power
    cut, or an event this version can't use, is skipped. A file that's there but can't be read raises: it is
    left in place and tried again next start, never mistaken for an empty logbook."""
    from .progress import sane
    text = path.read_text(errors="replace")
    out = []
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if sane(ev):
            out.append(ev)
    return out


class Store:
    """One connection, shared by the server's threads behind a lock. Opened on first use."""

    def __init__(self, path: Path, legacy: Path | None = None):
        self.path, self.legacy = path, legacy
        self.lock = threading.RLock()
        self._db: sqlite3.Connection | None = None

    def db(self) -> sqlite3.Connection:
        with self.lock:
            if self._db is None:
                self._db = self._open()
            return self._db

    def _open(self) -> sqlite3.Connection:
        """Under a lock file shared by every process that opens this database: two of them finding the same
        damage can't both set a file aside (the second would set aside the fresh one the first just made), and
        two can't import the old logbook at once."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = os.open(self.path.with_name(self.path.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self._private()
            try:
                db = self._connect()
            except sqlite3.DatabaseError as e:
                if isinstance(e, sqlite3.OperationalError):
                    raise                               # busy, disk full, no permission: not damage, never set aside
                traceback.print_exc()
                self._set_aside()
                db = self._connect()
            self._migrate(db)
            self._import_legacy(db)
            return db
        finally:
            os.close(lock)                              # closing it lets the lock go

    def _private(self) -> None:
        """The file, made or tightened to the Pi's user only before SQLite opens it: SQLite gives the -wal and
        -shm files it makes the database's own permissions, so a file copied in readable to all is fixed first."""
        os.close(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600))
        for suffix in ("", "-wal", "-shm"):
            f = self.path.with_name(self.path.name + suffix)
            try:
                os.chmod(f, 0o600)
            except FileNotFoundError:
                pass                                    # not there, or SQLite just tidied it away

    def _import_legacy(self, db: sqlite3.Connection) -> None:
        """Mission 1's first logbook file, if it's still there: its events go in ahead of anything logged here
        since (they're older), then it's renamed .imported (kept, not deleted). Unreadable: left for next time."""
        if self.legacy is None or not self.legacy.exists():
            return
        try:
            events = read_jsonl(self.legacy)
        except OSError:
            traceback.print_exc()
            return
        merge(db, events)
        os.replace(self.legacy, self.legacy.with_name(self.legacy.name + ".imported"))

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None, check_same_thread=False)
        try:
            db.execute("PRAGMA busy_timeout = 5000")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("quick_check failed")
            self._wal(db)
            # FULL for this connection: kids' catches are rare and precious, so each is on the card before the
            # screen says "Logged!". Collectors logging every few seconds will use NORMAL on their own connections.
            db.execute("PRAGMA synchronous = FULL")
        except sqlite3.DatabaseError:
            db.close()
            raise
        os.chmod(self.path, 0o600)
        return db

    @staticmethod
    def _wal(db: sqlite3.Connection, wait: float = 5.0) -> None:
        """Switch a new file to WAL (it stays WAL after that). SQLite answers "locked" at once, without the busy
        wait, if another connection is reading the file just then, so retry for a moment."""
        deadline = time.monotonic() + wait
        while db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
            try:
                db.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError as e:
                if "locked" not in str(e) or time.monotonic() > deadline:
                    raise
                time.sleep(0.02)

    def _set_aside(self) -> None:
        n = 1
        while self.path.with_name(f"{self.path.name}.damaged-{n}").exists():
            n += 1
        for suffix in ("", "-wal", "-shm"):
            f = self.path.with_name(self.path.name + suffix)
            if f.exists():
                os.replace(f, f.with_name(f"{self.path.name}.damaged-{n}{suffix}"))
        os.close(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600))

    def _migrate(self, db: sqlite3.Connection) -> None:
        """One step at a time, each reading the version under the write lock: two processes opening a new
        database at once can't both run the same step."""
        while True:
            db.execute("BEGIN IMMEDIATE")
            try:
                n = db.execute("PRAGMA user_version").fetchone()[0]
                if n >= len(MIGRATIONS):
                    db.execute("COMMIT")
                    return
                MIGRATIONS[n](db, self)
                db.execute(f"PRAGMA user_version = {n + 1}")
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def version(self) -> int:
        with self.lock:
            return self.db().execute("PRAGMA user_version").fetchone()[0]

    def changed(self) -> int:
        """A number that moves whenever any connection, here or in another process, commits a change."""
        with self.lock:
            db = self.db()
            return db.execute("PRAGMA data_version").fetchone()[0] * 1_000_000_007 + db.total_changes

    def close(self) -> None:
        with self.lock:
            if self._db is not None:
                self._db.close()
                self._db = None


def placed(existing: list[str], incoming: list[dict]) -> list:
    """Where each event from a backup goes among the ids already here, which never move relative to each other.
    A new one goes right after the event it followed in the backup; one with nothing before it that's here goes
    just before the event it came before; one with neither (a backup that shares nothing) goes ahead of
    everything, as history. So a catch made after a "new explorer" stays after it, even when two overlapping
    backups are restored. Returns the whole order: an id for a row already here, the event itself for a new one."""
    have = set(existing)
    once: dict = {}
    for e in incoming:                                  # the same event twice in a backup: its first place counts
        once.setdefault(e["id"], e)
    incoming = list(once.values())
    nxt: list[str | None] = [None] * len(incoming)
    ahead = None
    for i in range(len(incoming) - 1, -1, -1):          # for each, the next event after it that's already here
        nxt[i] = ahead
        if incoming[i]["id"] in have:
            ahead = incoming[i]["id"]
    # Each new event hangs off one place: after the event before it (here or new), before the next one that's
    # here, or at the front. Then one pass lays everything out: no searching, however long the logbook.
    after: dict[str, list] = {}
    before: dict[str, list] = {}
    front: list = []
    prev = None
    for i, e in enumerate(incoming):
        if e["id"] in have:
            prev = e["id"]
            continue
        if prev is not None:
            after.setdefault(prev, []).append(e)
        elif nxt[i] is not None:
            before.setdefault(nxt[i], []).append(e)
        else:
            front.append(e)
        prev = e["id"]
    order: list = []

    def lay(item) -> None:
        stack = [item]
        while stack:
            x = stack.pop()
            order.append(x)
            stack.extend(reversed(after.get(x["id"] if isinstance(x, dict) else x, [])))
    for e in front:
        lay(e)
    for x in existing:
        for e in before.get(x, []):
            lay(e)
        lay(x)
    return order


def merge(db: sqlite3.Connection, events: list[dict]) -> int:
    """Add the events this log doesn't have yet, each where placed() puts it, in one transaction: for a restore
    or the import. Rows already here keep their order and their contents (a newer version's events and damaged
    rows too); only their seq numbers change to make room. Returns how many were added."""
    db.execute("BEGIN IMMEDIATE")
    try:
        existing = [r[0] for r in db.execute("SELECT id FROM events ORDER BY seq")]
        order = placed(existing, events)
        new = sum(1 for o in order if isinstance(o, dict))
        if new:
            db.execute("UPDATE events SET seq = seq - (SELECT max(seq) FROM events) - 1")   # all out of the way, below zero
            for seq, o in enumerate(order, start=1):
                if isinstance(o, dict):
                    db.execute("INSERT INTO events (seq, id, body) VALUES (?, ?, ?)", (seq, o["id"], dumps(o)))
                else:
                    db.execute("UPDATE events SET seq = ? WHERE id = ?", (seq, o))
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    return new
