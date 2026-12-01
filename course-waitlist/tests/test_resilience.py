"""Failure modes: dependency outage, rollback atomicity."""
import pytest

from waitlist import DropStatus, EnrollStatus
from conftest import OID


def test_enroll_fails_closed_when_directory_down(make):
    c = make()
    c.directory.available = False
    r = c.enroll("a")
    assert r.status == EnrollStatus.ELIGIBILITY_UNAVAILABLE and not r.ok
    assert c.snap() == ((), ()) and c.events() == []
    c.directory.available = True
    assert c.enroll("a").status == EnrollStatus.ENROLLED       # retry succeeds


def test_drop_succeeds_but_promotion_deferred_when_directory_down(make):
    c = make(capacity=1)
    c.enroll("a"); c.enroll("b")
    c.directory.available = False
    r = c.drop("a")
    assert r.status == DropStatus.DROPPED and r.promotion_deferred and r.promoted_learner_id is None
    assert c.snap() == ((), ("b",))                            # b NOT skipped/removed; FIFO preserved
    assert ("PROMOTION_DEFERRED", "") in c.events()
    c.directory.available = True
    assert c.svc.refresh_waitlist(OID) == ["b"]                # reconciliation heals it
    c.check()


def test_exception_inside_transaction_rolls_back_state_and_events(make):
    c = make(capacity=1)
    c.enroll("a")
    before, ev = c.snap(), c.events()
    with pytest.raises(RuntimeError):
        with c.repo.transaction(OID) as tx:
            tx.offering.enrolled.clear()
            tx.offering.waitlist.append("zzz")
            tx.emit([])
            raise RuntimeError("boom")
    assert c.snap() == before and c.events() == ev
