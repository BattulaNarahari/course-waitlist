import time

import pytest

from waitlist import (InMemoryLearnerDirectory, InMemoryOfferingRepository,
                      RegistrationService, SqliteOfferingRepository)

OID = "CS201-2026S1"


class SlowDirectory(InMemoryLearnerDirectory):
    """Simulates a remote lookup; widens race windows."""

    def completed_courses(self, learner_id):
        time.sleep(0.001)
        return super().completed_courses(learner_id)


class Backend:
    def __init__(self, kind, path):
        self.kind, self.path = kind, path
        self._mem = InMemoryOfferingRepository() if kind == "memory" else None

    def repo(self):
        """A fresh repository handle. For sqlite this simulates another app node/process."""
        return self._mem if self.kind == "memory" else SqliteOfferingRepository(self.path)


class Ctx:
    def __init__(self, backend, capacity, prereqs, directory):
        self.backend, self.directory, self.prereqs = backend, directory, frozenset(prereqs)
        self.repo = backend.repo()
        self.repo.create_offering(OID, capacity, prereqs)
        self.svc = RegistrationService(self.repo, directory)

    def new_node(self):
        return RegistrationService(self.backend.repo(), self.directory)

    def enroll(self, l, svc=None): return (svc or self.svc).enroll(OID, l)
    def drop(self, l, svc=None): return (svc or self.svc).drop(OID, l)
    def snap(self): return self.svc.snapshot(OID)
    def events(self): return [(e.type.value, e.learner_id) for e in self.repo.outbox(OID)]

    def eligible(self, l):
        c = self.directory.completed_courses(l)
        return c is not None and self.prereqs <= c

    def check(self):
        self.repo.snapshot(OID).check_invariants(self.eligible)


@pytest.fixture(params=["memory", "sqlite"])
def backend(request, tmp_path):
    return Backend(request.param, str(tmp_path / "waitlist.db"))


@pytest.fixture
def make(backend):
    def _make(capacity=2, prereqs=("CS101",), learners=("a", "b", "c", "d"), directory=None):
        d = directory or InMemoryLearnerDirectory()
        for l in learners:
            d.register(l, ["CS101"])
        d.register("noprereq", [])
        return Ctx(backend, capacity, prereqs, d)
    return _make
