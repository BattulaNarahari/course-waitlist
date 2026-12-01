"""SQLite adapter (stdlib only). Demonstrates the production persistence pattern:

* one short transaction per command, writers serialised per database with
  BEGIN IMMEDIATE (Postgres equivalent: SELECT ... FOR UPDATE on the offering row),
* structural invariants re-enforced by the database (PK/UNIQUE + triggers) as a
  backstop to the domain logic,
* transactional outbox: events commit atomically with the state change.

A new connection per transaction keeps the adapter thread-safe and multi-process safe.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Iterable, List

from ..domain import Event, EventType, Offering
from ..ports import OfferingNotFound, Transaction

DDL = """
CREATE TABLE IF NOT EXISTS offering (
    offering_id   TEXT PRIMARY KEY,
    capacity      INTEGER NOT NULL CHECK (capacity >= 1),
    prerequisites TEXT NOT NULL            -- JSON array of course codes
);
CREATE TABLE IF NOT EXISTS enrollment (
    offering_id TEXT NOT NULL REFERENCES offering(offering_id),
    learner_id  TEXT NOT NULL,
    PRIMARY KEY (offering_id, learner_id)  -- I2: no duplicate enrollment
);
CREATE TABLE IF NOT EXISTS waitlist (
    offering_id TEXT NOT NULL REFERENCES offering(offering_id),
    learner_id  TEXT NOT NULL,
    position    INTEGER NOT NULL,          -- monotonic arrival sequence (FIFO key)
    PRIMARY KEY (offering_id, learner_id), -- I2: no duplicate waitlist entry
    UNIQUE (offering_id, position)
);
CREATE TABLE IF NOT EXISTS outbox (        -- transactional outbox
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    offering_id TEXT NOT NULL,
    type        TEXT NOT NULL,
    learner_id  TEXT NOT NULL,
    detail      TEXT NOT NULL,
    created_at  REAL NOT NULL,
    published   INTEGER NOT NULL DEFAULT 0
);
CREATE TRIGGER IF NOT EXISTS enrollment_capacity BEFORE INSERT ON enrollment      -- I1
WHEN (SELECT COUNT(*) FROM enrollment WHERE offering_id = NEW.offering_id)
     >= (SELECT capacity FROM offering WHERE offering_id = NEW.offering_id)
BEGIN SELECT RAISE(ABORT, 'capacity exceeded'); END;
CREATE TRIGGER IF NOT EXISTS enrollment_not_waitlisted BEFORE INSERT ON enrollment -- I3
WHEN EXISTS (SELECT 1 FROM waitlist WHERE offering_id = NEW.offering_id AND learner_id = NEW.learner_id)
BEGIN SELECT RAISE(ABORT, 'learner is waitlisted'); END;
CREATE TRIGGER IF NOT EXISTS waitlist_not_enrolled BEFORE INSERT ON waitlist       -- I3
WHEN EXISTS (SELECT 1 FROM enrollment WHERE offering_id = NEW.offering_id AND learner_id = NEW.learner_id)
BEGIN SELECT RAISE(ABORT, 'learner is enrolled'); END;
"""


class SqliteOfferingRepository:
    def __init__(self, path: str, busy_timeout_s: float = 30.0) -> None:
        self._path = path
        self._timeout = busy_timeout_s
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(DDL)
        finally:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=self._timeout, isolation_level=None)
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # ------------------------------------------------------------ admin
    def create_offering(self, offering_id: str, capacity: int, prerequisites: Iterable[str] = ()) -> None:
        o = Offering(offering_id, capacity, prerequisites)   # validates
        conn = self._connect()
        try:
            conn.execute("INSERT INTO offering VALUES (?,?,?)",
                         (offering_id, capacity, json.dumps(sorted(o.prerequisites))))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"offering {offering_id!r} already exists") from exc
        finally:
            conn.close()

    # ------------------------------------------------------ read helpers
    @staticmethod
    def _load(conn: sqlite3.Connection, offering_id: str) -> Offering:
        row = conn.execute("SELECT capacity, prerequisites FROM offering WHERE offering_id=?",
                           (offering_id,)).fetchone()
        if row is None:
            raise OfferingNotFound(offering_id)
        enrolled = [r[0] for r in conn.execute(
            "SELECT learner_id FROM enrollment WHERE offering_id=? ORDER BY rowid", (offering_id,))]
        waitlist = [r[0] for r in conn.execute(
            "SELECT learner_id FROM waitlist WHERE offering_id=? ORDER BY position", (offering_id,))]
        return Offering(offering_id, row[0], json.loads(row[1]), enrolled, waitlist)

    @staticmethod
    def _flush(conn, before: Offering, after: Offering, events: List[Event]) -> None:
        oid = after.offering_id
        # deletes first, so a promotion (waitlist -> enrolled) never trips the triggers
        for l in set(before.enrolled) - set(after.enrolled):
            conn.execute("DELETE FROM enrollment WHERE offering_id=? AND learner_id=?", (oid, l))
        for l in set(before.waitlist) - set(after.waitlist):
            conn.execute("DELETE FROM waitlist WHERE offering_id=? AND learner_id=?", (oid, l))
        for l in [x for x in after.enrolled if x not in set(before.enrolled)]:
            conn.execute("INSERT INTO enrollment VALUES (?,?)", (oid, l))
        new_waiters = [x for x in after.waitlist if x not in set(before.waitlist)]
        if new_waiters:
            nxt = conn.execute("SELECT COALESCE(MAX(position),0) FROM waitlist WHERE offering_id=?",
                               (oid,)).fetchone()[0]
            for i, l in enumerate(new_waiters, start=1):
                conn.execute("INSERT INTO waitlist VALUES (?,?,?)", (oid, l, nxt + i))
        now = time.time()
        for e in events:
            conn.execute("INSERT INTO outbox (offering_id,type,learner_id,detail,created_at) VALUES (?,?,?,?,?)",
                         (oid, e.type.value, e.learner_id, e.detail, now))

    # ------------------------------------------------------------- UoW
    @contextmanager
    def transaction(self, offering_id: str):
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")          # take the write lock BEFORE reading
            current = self._load(conn, offering_id)
            tx = Transaction(current.copy())
            yield tx
            self._flush(conn, current, tx.offering, tx.events)
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def snapshot(self, offering_id: str) -> Offering:
        conn = self._connect()
        try:
            return self._load(conn, offering_id)
        finally:
            conn.close()

    def outbox(self, offering_id: str) -> List[Event]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT type, learner_id, detail FROM outbox WHERE offering_id=? ORDER BY id",
                                (offering_id,)).fetchall()
            return [Event(EventType(t), offering_id, l, d) for t, l, d in rows]
        finally:
            conn.close()
