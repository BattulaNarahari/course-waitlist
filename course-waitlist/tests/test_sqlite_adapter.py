"""Adapter-specific: the database is a second line of defence for invariants."""
import sqlite3

import pytest

from waitlist import (InMemoryLearnerDirectory, RegistrationService, SqliteOfferingRepository)
from conftest import OID


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "w.db")
    repo = SqliteOfferingRepository(path)
    repo.create_offering(OID, 1, ["CS101"])
    return path, repo


def raw(path):
    c = sqlite3.connect(path, isolation_level=None)
    c.execute("PRAGMA foreign_keys=ON")
    return c


def test_db_rejects_over_capacity_even_if_app_logic_is_bypassed(db):
    path, _ = db
    c = raw(path)
    c.execute("INSERT INTO enrollment VALUES (?,?)", (OID, "a"))
    with pytest.raises(sqlite3.DatabaseError, match="capacity"):
        c.execute("INSERT INTO enrollment VALUES (?,?)", (OID, "b"))


def test_db_rejects_duplicate_enrollment_and_waitlist_entries(db):
    path, _ = db
    c = raw(path)
    c.execute("INSERT INTO waitlist VALUES (?,?,1)", (OID, "w"))
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO waitlist VALUES (?,?,2)", (OID, "w"))


def test_db_rejects_learner_both_enrolled_and_waitlisted(db):
    path, _ = db
    c = raw(path)
    c.execute("INSERT INTO waitlist VALUES (?,?,1)", (OID, "x"))
    with pytest.raises(sqlite3.DatabaseError, match="waitlisted"):
        c.execute("INSERT INTO enrollment VALUES (?,?)", (OID, "x"))


def test_state_survives_process_restart(db):
    path, repo = db
    d = InMemoryLearnerDirectory()
    for l in "abc":
        d.register(l, ["CS101"])
    svc = RegistrationService(repo, d)
    for l in "abc":
        svc.enroll(OID, l)
    svc2 = RegistrationService(SqliteOfferingRepository(path), d)     # "restart"
    assert svc2.snapshot(OID) == (("a",), ("b", "c"))
    assert svc2.drop(OID, "a").promoted_learner_id == "b"
    assert svc2.snapshot(OID) == (("b",), ("c",))


def test_waitlist_order_is_stable_after_mid_queue_removal(db):
    path, repo = db
    d = InMemoryLearnerDirectory()
    for l in "abcd":
        d.register(l, ["CS101"])
    svc = RegistrationService(repo, d)
    for l in "abcd":
        svc.enroll(OID, l)
    svc.drop(OID, "c")                      # remove from middle of queue
    svc.enroll(OID, "c")                    # re-join => goes to the BACK
    assert svc.snapshot(OID) == (("a",), ("b", "d", "c"))
