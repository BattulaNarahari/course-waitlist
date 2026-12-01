"""Behavioural contract: runs against BOTH adapters (memory + sqlite)."""
import pytest

from waitlist import (DropStatus, EnrollStatus, InMemoryOfferingRepository, Offering,
                      RegistrationService, InMemoryLearnerDirectory)
from conftest import OID


# ---- AC1
def test_enroll_when_capacity_available(make):
    c = make()
    assert c.enroll("a").status == EnrollStatus.ENROLLED
    assert c.snap() == (("a",), ())


# ---- AC2
def test_full_course_joins_waitlist_with_position(make):
    c = make(capacity=1)
    c.enroll("a")
    r = c.enroll("b")
    assert r.status == EnrollStatus.WAITLISTED and r.waitlist_position == 1
    assert c.enroll("c").waitlist_position == 2
    c.check()


def test_duplicate_requests_create_no_duplicate_records(make):
    c = make(capacity=1)
    c.enroll("a"); c.enroll("b")
    assert c.enroll("a").status == EnrollStatus.ALREADY_ENROLLED
    r = c.enroll("b")
    assert r.status == EnrollStatus.ALREADY_WAITLISTED and r.waitlist_position == 1
    assert c.snap() == (("a",), ("b",))
    c.check()


def test_duplicate_request_does_not_call_directory(make):
    c = make(capacity=1)
    c.enroll("a")
    c.directory.available = False          # a replay must still succeed during an outage
    assert c.enroll("a").status == EnrollStatus.ALREADY_ENROLLED


# ---- AC3
def test_drop_promotes_earliest_waitlisted(make):
    c = make(capacity=1)
    for l in "abcd":
        c.enroll(l)
    r = c.drop("a")
    assert r.status == DropStatus.DROPPED and r.promoted_learner_id == "b"
    assert c.snap() == (("b",), ("c", "d"))
    assert c.drop("b").promoted_learner_id == "c"
    c.check()


def test_drop_with_empty_waitlist_frees_seat(make):
    c = make()
    c.enroll("a")
    r = c.drop("a")
    assert r.ok and r.promoted_learner_id is None
    assert c.repo.snapshot(OID).seats_available == 2


# ---- AC4
def test_prerequisite_failure_not_enrolled_or_waitlisted(make):
    c = make()
    r = c.enroll("noprereq")
    assert r.status == EnrollStatus.PREREQUISITE_NOT_MET and "CS101" in r.message
    assert c.snap() == ((), ())


def test_prerequisite_failure_when_full_is_not_waitlisted(make):
    c = make(capacity=1)
    c.enroll("a")
    assert c.enroll("noprereq").status == EnrollStatus.PREREQUISITE_NOT_MET
    assert c.snap() == (("a",), ())


def test_all_prerequisites_required(make):
    c = make(prereqs=("CS101", "MA101"), learners=())
    c.directory.register("half", ["CS101"])
    c.directory.register("full", ["CS101", "MA101"])
    assert c.enroll("half").status == EnrollStatus.PREREQUISITE_NOT_MET
    assert c.enroll("full").status == EnrollStatus.ENROLLED


def test_ineligible_at_front_is_skipped_but_keeps_position(make):
    c = make(capacity=1, learners=("a", "x", "b"))
    for l in ("a", "x", "b"):
        c.enroll(l)
    c.directory.remove_completed("x", "CS101")           # x loses eligibility while queued
    assert c.drop("a").promoted_learner_id == "b"         # x skipped
    assert c.snap() == (("b",), ("x",))                   # x retained, position kept
    c.directory.add_completed("x", "CS101")
    c.drop("b")
    assert c.snap() == (("x",), ())


def test_refresh_waitlist_fills_free_seat_after_records_change(make):
    c = make(capacity=1, learners=("a", "x"))
    c.enroll("a"); c.enroll("x")
    c.directory.remove_completed("x", "CS101")
    c.drop("a")
    assert c.snap() == ((), ("x",))
    c.directory.add_completed("x", "CS101")
    assert c.svc.refresh_waitlist(OID) == ["x"]
    c.check()


def test_unknown_learner_rejected(make):
    assert make().enroll("ghost").status == EnrollStatus.UNKNOWN_LEARNER


# ---- AC5
def test_repeated_drop_is_clear_and_harmless(make):
    c = make(capacity=1)
    c.enroll("a"); c.enroll("b")
    c.drop("a")
    before, ev = c.snap(), c.events()
    assert c.drop("a").status == DropStatus.NOT_REGISTERED
    assert c.snap() == before and c.events() == ev        # no state, no events


def test_drop_never_registered_learner(make):
    assert make().drop("zzz").status == DropStatus.NOT_REGISTERED


def test_drop_from_waitlist_removes_entry_only(make):
    c = make(capacity=1)
    for l in "abc":
        c.enroll(l)
    assert c.drop("b").status == DropStatus.REMOVED_FROM_WAITLIST
    assert c.snap() == (("a",), ("c",))


@pytest.mark.parametrize("bad", [None, "", "   ", 42, ["a"]])
def test_invalid_learner_ids(make, bad):
    c = make()
    assert c.enroll(bad).status == EnrollStatus.INVALID_REQUEST
    assert c.drop(bad).status == DropStatus.INVALID_REQUEST
    assert c.snap() == ((), ()) and c.events() == []


def test_unknown_offering(make):
    c = make()
    assert c.svc.enroll("NOPE", "a").status == EnrollStatus.OFFERING_NOT_FOUND
    assert c.svc.drop("NOPE", "a").status == DropStatus.OFFERING_NOT_FOUND


@pytest.mark.parametrize("cap", [0, -1, 1.5, "3", True])
def test_invalid_capacity(cap):
    with pytest.raises(ValueError):
        Offering("X", cap)


def test_duplicate_offering_creation_rejected(make):
    with pytest.raises(ValueError):
        make().repo.create_offering(OID, 5)


# ---- Events (transactional outbox)
def test_event_stream_for_full_lifecycle(make):
    c = make(capacity=1)
    c.enroll("a"); c.enroll("b"); c.enroll("b"); c.drop("a"); c.drop("a")
    assert c.events() == [
        ("LEARNER_ENROLLED", "a"), ("LEARNER_WAITLISTED", "b"),
        ("LEARNER_DROPPED", "a"), ("LEARNER_PROMOTED", "b"),
    ]


def test_rejections_emit_no_events(make):
    c = make()
    c.enroll("noprereq"); c.enroll("ghost"); c.drop("zzz")
    assert c.events() == []
