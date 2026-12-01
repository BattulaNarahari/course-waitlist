"""Model-based check: random op sequences must give identical results on both
adapters and never violate invariants."""
import random

import pytest

from conftest import Backend, Ctx
from waitlist import InMemoryLearnerDirectory


@pytest.mark.parametrize("seed", range(8))
def test_adapters_are_behaviourally_equivalent(seed, tmp_path):
    rng = random.Random(seed)
    learners = [f"u{i}" for i in range(12)] + ["noprereq", "ghost"]
    ctxs = []
    for kind in ("memory", "sqlite"):
        d = InMemoryLearnerDirectory()
        for l in learners[:12]:
            d.register(l, ["CS101"])
        d.register("noprereq", [])
        ctxs.append(Ctx(Backend(kind, str(tmp_path / f"{seed}.db")), 3, ["CS101"], d))
    for _ in range(250):
        op, who = rng.choice(["enroll", "enroll", "drop"]), rng.choice(learners)
        if rng.random() < 0.05 and who.startswith("u"):   # decide ONCE, apply to both worlds
            revoke = rng.random() < 0.5
            for c in ctxs:
                (c.directory.remove_completed if revoke else c.directory.add_completed)(who, "CS101")
        results = [getattr(c, op)(who) for c in ctxs]
        assert results[0] == results[1], (op, who)
        assert ctxs[0].snap() == ctxs[1].snap()
        for c in ctxs:
            c.repo.snapshot("CS201-2026S1").check_invariants()   # I1-I3 always hold
    assert ctxs[0].events() == ctxs[1].events()
