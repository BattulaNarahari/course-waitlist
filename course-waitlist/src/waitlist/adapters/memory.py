"""In-memory adapters: fast, used for unit tests and as the reference behaviour."""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Dict, FrozenSet, Iterable, List, Optional, Set

from ..domain import Event, Offering
from ..ports import OfferingNotFound, Transaction


class InMemoryOfferingRepository:
    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._offerings: Dict[str, Offering] = {}
        self._locks: Dict[str, threading.Lock] = {}
        self._outbox: Dict[str, List[Event]] = {}

    def create_offering(self, offering_id: str, capacity: int, prerequisites: Iterable[str] = ()) -> None:
        o = Offering(offering_id, capacity, prerequisites)   # validates
        with self._guard:
            if offering_id in self._offerings:
                raise ValueError(f"offering {offering_id!r} already exists")
            self._offerings[offering_id] = o
            self._locks[offering_id] = threading.Lock()
            self._outbox[offering_id] = []

    def _lock_for(self, offering_id: str) -> threading.Lock:
        with self._guard:
            if offering_id not in self._offerings:
                raise OfferingNotFound(offering_id)
            return self._locks[offering_id]

    @contextmanager
    def transaction(self, offering_id: str):
        lock = self._lock_for(offering_id)
        with lock:
            working = self._offerings[offering_id].copy()    # copy-on-write => rollback is free
            tx = Transaction(working)
            yield tx
            self._offerings[offering_id] = working            # commit (only reached if no exception)
            self._outbox[offering_id].extend(tx.events)

    def snapshot(self, offering_id: str) -> Offering:
        with self._lock_for(offering_id):
            return self._offerings[offering_id].copy()

    def outbox(self, offering_id: str) -> List[Event]:
        with self._lock_for(offering_id):
            return list(self._outbox[offering_id])


class InMemoryLearnerDirectory:
    """Stand-in for the learner / transcript service."""

    def __init__(self) -> None:
        self._completed: Dict[str, Set[str]] = {}
        self.available = True

    def register(self, learner_id: str, completed: Iterable[str] = ()) -> None:
        self._completed[learner_id] = set(completed)

    def add_completed(self, learner_id: str, course_code: str) -> None:
        self._completed[learner_id].add(course_code)

    def remove_completed(self, learner_id: str, course_code: str) -> None:
        self._completed[learner_id].discard(course_code)

    def completed_courses(self, learner_id: str) -> Optional[FrozenSet[str]]:
        from ..ports import DirectoryUnavailable
        if not self.available:
            raise DirectoryUnavailable("simulated outage")
        c = self._completed.get(learner_id)
        return None if c is None else frozenset(c)
