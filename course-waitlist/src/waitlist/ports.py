"""Ports (interfaces) the application service depends on."""
from __future__ import annotations

from typing import ContextManager, FrozenSet, Iterable, List, Optional, Protocol

from .domain import Event, Offering


class OfferingNotFound(Exception):
    pass


class DirectoryUnavailable(Exception):
    """The learner/eligibility dependency could not be reached."""


class Transaction:
    """Unit of work handed out by a repository. State changes to `offering`
    and events passed to `emit` are committed atomically, or not at all."""

    def __init__(self, offering: Offering) -> None:
        self.offering = offering
        self.events: List[Event] = []

    def emit(self, events: Iterable[Event]) -> None:
        self.events.extend(events)


class OfferingRepository(Protocol):
    def create_offering(self, offering_id: str, capacity: int,
                        prerequisites: Iterable[str] = ()) -> None: ...

    def transaction(self, offering_id: str) -> ContextManager[Transaction]:
        """Serialises writers per offering. Raises OfferingNotFound.
        Commits on normal exit, rolls back if the block raises."""

    def snapshot(self, offering_id: str) -> Offering: ...

    def outbox(self, offering_id: str) -> List[Event]: ...


class LearnerDirectory(Protocol):
    def completed_courses(self, learner_id: str) -> Optional[FrozenSet[str]]:
        """None = unknown learner. May raise DirectoryUnavailable."""
