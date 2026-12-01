"""Application service: orchestrates validation, one transaction per command,
eligibility lookups and event recording. Contains no business rules of its own."""
from __future__ import annotations

from dataclasses import replace
from typing import List, Tuple

from .domain import (DropStatus, Eligibility, EnrollStatus, Event, EventType, Offering,
                     Result, is_valid_id)
from .ports import (DirectoryUnavailable, LearnerDirectory, OfferingNotFound,
                    OfferingRepository)


class RegistrationService:
    def __init__(self, repo: OfferingRepository, directory: LearnerDirectory) -> None:
        self._repo = repo
        self._directory = directory

    # ------------------------------------------------------------- helpers
    def _eligibility(self, offering: Offering, learner_id: str) -> Eligibility:
        completed = self._directory.completed_courses(learner_id)   # may raise
        if completed is None:
            return Eligibility(known=False)
        return Eligibility(known=True, missing=frozenset(offering.prerequisites - completed))

    def _promotion_predicate(self, offering: Offering):
        """Fail-soft: if the directory is down, nobody is promoted (FIFO is not
        bypassed) and the caller records PROMOTION_DEFERRED for reconciliation."""
        state = {"deferred": False}

        def is_eligible(learner_id: str) -> bool:
            if state["deferred"]:
                return False
            try:
                return self._eligibility(offering, learner_id).eligible
            except DirectoryUnavailable:
                state["deferred"] = True
                return False

        return is_eligible, state

    # ------------------------------------------------------------ commands
    def enroll(self, offering_id: str, learner_id: str) -> Result:
        if not is_valid_id(offering_id) or not is_valid_id(learner_id):
            return Result(EnrollStatus.INVALID_REQUEST, "offering_id and learner_id must be non-empty strings")
        try:
            with self._repo.transaction(offering_id) as tx:
                o = tx.offering
                result, events = o.enroll(learner_id, lambda: self._eligibility(o, learner_id))
                tx.emit(events)
                return result
        except OfferingNotFound:
            return Result(EnrollStatus.OFFERING_NOT_FOUND, "offering not found", offering_id, learner_id)
        except DirectoryUnavailable:   # transaction already rolled back
            return Result(EnrollStatus.ELIGIBILITY_UNAVAILABLE,
                          "eligibility service unavailable; no changes made, retry later",
                          offering_id, learner_id)

    def drop(self, offering_id: str, learner_id: str) -> Result:
        if not is_valid_id(offering_id) or not is_valid_id(learner_id):
            return Result(DropStatus.INVALID_REQUEST, "offering_id and learner_id must be non-empty strings")
        try:
            with self._repo.transaction(offering_id) as tx:
                o = tx.offering
                is_eligible, state = self._promotion_predicate(o)
                result, events = o.drop(learner_id, is_eligible)
                if state["deferred"]:
                    events.append(Event(EventType.PROMOTION_DEFERRED, offering_id, "",
                                        "eligibility unavailable"))
                    result = replace(result, promotion_deferred=True,
                                     message="dropped; promotion deferred (eligibility unavailable)")
                tx.emit(events)
                return result
        except OfferingNotFound:
            return Result(DropStatus.OFFERING_NOT_FOUND, "offering not found", offering_id, learner_id)

    def refresh_waitlist(self, offering_id: str) -> List[str]:
        """Reconciliation: fill free seats. Safe to call repeatedly / from a scheduler."""
        with self._repo.transaction(offering_id) as tx:
            o = tx.offering
            is_eligible, state = self._promotion_predicate(o)
            promoted, events = o.refresh(is_eligible)
            if state["deferred"]:
                events.append(Event(EventType.PROMOTION_DEFERRED, offering_id, "", "eligibility unavailable"))
            tx.emit(events)
            return promoted

    # --------------------------------------------------------------- queries
    def snapshot(self, offering_id: str) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
        o = self._repo.snapshot(offering_id)
        return tuple(o.enrolled), tuple(o.waitlist)
