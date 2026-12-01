"""Pure domain model: the Offering aggregate. No I/O, no locking, no clock.

The aggregate is the consistency boundary: every invariant below is enforced
here, and (defence in depth) the SQLite adapter re-enforces the structural
ones with constraints/triggers.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, FrozenSet, Iterable, List, Optional, Tuple


class EnrollStatus(str, Enum):
    ENROLLED = "ENROLLED"
    WAITLISTED = "WAITLISTED"
    ALREADY_ENROLLED = "ALREADY_ENROLLED"          # idempotent replay
    ALREADY_WAITLISTED = "ALREADY_WAITLISTED"      # idempotent replay
    PREREQUISITE_NOT_MET = "PREREQUISITE_NOT_MET"
    UNKNOWN_LEARNER = "UNKNOWN_LEARNER"
    OFFERING_NOT_FOUND = "OFFERING_NOT_FOUND"
    ELIGIBILITY_UNAVAILABLE = "ELIGIBILITY_UNAVAILABLE"  # dependency down; retryable
    INVALID_REQUEST = "INVALID_REQUEST"


class DropStatus(str, Enum):
    DROPPED = "DROPPED"
    REMOVED_FROM_WAITLIST = "REMOVED_FROM_WAITLIST"
    NOT_REGISTERED = "NOT_REGISTERED"              # repeated / unknown drop
    OFFERING_NOT_FOUND = "OFFERING_NOT_FOUND"
    INVALID_REQUEST = "INVALID_REQUEST"


class EventType(str, Enum):
    LEARNER_ENROLLED = "LEARNER_ENROLLED"
    LEARNER_WAITLISTED = "LEARNER_WAITLISTED"
    LEARNER_DROPPED = "LEARNER_DROPPED"
    LEARNER_PROMOTED = "LEARNER_PROMOTED"
    LEARNER_REMOVED_FROM_WAITLIST = "LEARNER_REMOVED_FROM_WAITLIST"
    PROMOTION_DEFERRED = "PROMOTION_DEFERRED"      # seat free but eligibility could not be checked


@dataclass(frozen=True)
class Event:
    type: EventType
    offering_id: str
    learner_id: str = ""
    detail: str = ""


@dataclass(frozen=True)
class Result:
    status: Enum
    message: str
    offering_id: Optional[str] = None
    learner_id: Optional[str] = None
    promoted_learner_id: Optional[str] = None
    waitlist_position: Optional[int] = None        # 1-based
    promotion_deferred: bool = False

    @property
    def ok(self) -> bool:
        return self.status in (EnrollStatus.ENROLLED, EnrollStatus.WAITLISTED,
                               DropStatus.DROPPED, DropStatus.REMOVED_FROM_WAITLIST)


@dataclass(frozen=True)
class Eligibility:
    known: bool
    missing: FrozenSet[str] = frozenset()

    @property
    def eligible(self) -> bool:
        return self.known and not self.missing


def is_valid_id(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


class Offering:
    """Aggregate for ONE course offering."""

    def __init__(self, offering_id: str, capacity: int, prerequisites: Iterable[str] = (),
                 enrolled: Iterable[str] = (), waitlist: Iterable[str] = ()) -> None:
        if not is_valid_id(offering_id):
            raise ValueError("offering_id must be a non-empty string")
        if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 1:
            raise ValueError("capacity must be a positive integer")
        self.offering_id = offering_id
        self.capacity = capacity
        self.prerequisites: FrozenSet[str] = frozenset(prerequisites)
        self.enrolled: List[str] = list(enrolled)    # enrollment order
        self.waitlist: List[str] = list(waitlist)    # index 0 = front of FIFO queue

    def copy(self) -> "Offering":
        return Offering(self.offering_id, self.capacity, self.prerequisites,
                        self.enrolled, self.waitlist)

    @property
    def seats_available(self) -> int:
        return self.capacity - len(self.enrolled)

    # ---------------------------------------------------------------- commands
    def enroll(self, learner_id: str,
               eligibility: Callable[[], Eligibility]) -> Tuple[Result, List[Event]]:
        """`eligibility` is lazy so duplicate requests never touch the directory."""
        oid = self.offering_id
        if learner_id in self.enrolled:
            return Result(EnrollStatus.ALREADY_ENROLLED, "already enrolled", oid, learner_id), []
        if learner_id in self.waitlist:
            pos = self.waitlist.index(learner_id) + 1
            return Result(EnrollStatus.ALREADY_WAITLISTED, "already on waitlist",
                          oid, learner_id, waitlist_position=pos), []
        e = eligibility()
        if not e.known:
            return Result(EnrollStatus.UNKNOWN_LEARNER, "learner not found", oid, learner_id), []
        if not e.eligible:
            return Result(EnrollStatus.PREREQUISITE_NOT_MET,
                          f"missing prerequisites: {', '.join(sorted(e.missing))}",
                          oid, learner_id), []
        if self.seats_available > 0:
            self.enrolled.append(learner_id)
            return (Result(EnrollStatus.ENROLLED, "enrolled", oid, learner_id),
                    [Event(EventType.LEARNER_ENROLLED, oid, learner_id)])
        self.waitlist.append(learner_id)
        pos = len(self.waitlist)
        return (Result(EnrollStatus.WAITLISTED, "course full; added to waitlist",
                       oid, learner_id, waitlist_position=pos),
                [Event(EventType.LEARNER_WAITLISTED, oid, learner_id, f"position={pos}")])

    def drop(self, learner_id: str,
             is_eligible: Callable[[str], bool]) -> Tuple[Result, List[Event]]:
        oid = self.offering_id
        if learner_id in self.enrolled:
            self.enrolled.remove(learner_id)
            events = [Event(EventType.LEARNER_DROPPED, oid, learner_id)]
            promoted = self.promote_one(is_eligible)
            if promoted:
                events.append(Event(EventType.LEARNER_PROMOTED, oid, promoted))
            msg = (f"dropped; promoted {promoted}" if promoted
                   else "dropped; no eligible waitlisted learner")
            return Result(DropStatus.DROPPED, msg, oid, learner_id,
                          promoted_learner_id=promoted), events
        if learner_id in self.waitlist:
            self.waitlist.remove(learner_id)
            return (Result(DropStatus.REMOVED_FROM_WAITLIST, "removed from waitlist", oid, learner_id),
                    [Event(EventType.LEARNER_REMOVED_FROM_WAITLIST, oid, learner_id)])
        return Result(DropStatus.NOT_REGISTERED, "learner is not enrolled or waitlisted",
                      oid, learner_id), []

    def promote_one(self, is_eligible: Callable[[str], bool]) -> Optional[str]:
        """Earliest ELIGIBLE waiter takes a free seat. Ineligible waiters are
        skipped but keep their position (policy P2 in DESIGN.md)."""
        if self.seats_available <= 0:
            return None
        for i, learner_id in enumerate(self.waitlist):
            if is_eligible(learner_id):
                del self.waitlist[i]
                self.enrolled.append(learner_id)
                return learner_id
        return None

    def refresh(self, is_eligible: Callable[[str], bool]) -> Tuple[List[str], List[Event]]:
        promoted: List[str] = []
        while (p := self.promote_one(is_eligible)) is not None:
            promoted.append(p)
        return promoted, [Event(EventType.LEARNER_PROMOTED, self.offering_id, p) for p in promoted]

    # -------------------------------------------------------------- invariants
    def check_invariants(self, is_eligible: Optional[Callable[[str], bool]] = None) -> None:
        assert len(self.enrolled) <= self.capacity, "I1 over capacity"
        assert len(set(self.enrolled)) == len(self.enrolled), "I2 duplicate enrollment"
        assert len(set(self.waitlist)) == len(self.waitlist), "I2 duplicate waitlist entry"
        assert not (set(self.enrolled) & set(self.waitlist)), "I3 enrolled and waitlisted"
        if is_eligible is not None and self.seats_available > 0:
            assert not any(is_eligible(l) for l in self.waitlist), \
                "I4 free seat while an eligible learner waits"
