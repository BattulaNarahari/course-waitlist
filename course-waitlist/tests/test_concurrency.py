"""Concurrency: contention within a node and across independent nodes."""
import threading

from waitlist import DropStatus
from conftest import SlowDirectory


def run_all(fn, args):
    ts = [threading.Thread(target=fn, args=(a,)) for a in args]
    [t.start() for t in ts]; [t.join() for t in ts]


def test_concurrent_enrollment_never_exceeds_capacity(make):
    n, cap = 60, 5
    ids = [f"u{i}" for i in range(n)]
    c = make(capacity=cap, learners=ids)
    barrier = threading.Barrier(n)

    def go(l):
        barrier.wait(); c.enroll(l); c.enroll(l)

    run_all(go, ids)
    enrolled, waitlist = c.snap()
    assert len(enrolled) == cap and len(waitlist) == n - cap
    assert len(set(enrolled) | set(waitlist)) == n
    c.check()


def test_concurrent_drops_promote_each_waiter_once(make):
    ids = [f"u{i}" for i in range(20)]
    c = make(capacity=5, learners=ids)
    for l in ids:
        c.enroll(l)
    enrolled, waitlist = c.snap()
    barrier = threading.Barrier(len(enrolled) * 2)
    results = []

    def go(l):
        barrier.wait(); results.append(c.drop(l))

    ts = [threading.Thread(target=go, args=(l,)) for l in enrolled for _ in range(2)]
    [t.start() for t in ts]; [t.join() for t in ts]
    new_enrolled, new_wait = c.snap()
    assert set(new_enrolled) == set(waitlist[:5]) and new_wait == waitlist[5:]   # FIFO
    assert sum(r.status == DropStatus.DROPPED for r in results) == 5
    assert sum(r.status == DropStatus.NOT_REGISTERED for r in results) == 5
    c.check()


def test_same_learner_double_request_with_slow_directory(make):
    """Two threads race to enroll the SAME learner while the eligibility lookup is slow.
    Fails if per-offering serialisation is removed (memory lock / BEGIN IMMEDIATE)."""
    n, cap = 20, 3
    ids = [f"u{i}" for i in range(n)]
    c = make(capacity=cap, learners=ids, directory=SlowDirectory())
    barrier = threading.Barrier(n * 2)

    def go(l):
        barrier.wait(); c.enroll(l)

    ts = [threading.Thread(target=go, args=(l,)) for l in ids for _ in range(2)]
    [t.start() for t in ts]; [t.join() for t in ts]
    enrolled, waitlist = c.snap()
    assert len(enrolled) == cap and len(waitlist) == n - cap
    assert len(set(enrolled) | set(waitlist)) == n
    c.check()


def test_multiple_app_nodes_share_one_store(make):
    """Separate service+repository instances (= separate app nodes) racing on one
    store. A process-local lock alone would NOT pass this for the sqlite backend."""
    n, cap = 40, 4
    ids = [f"u{i}" for i in range(n)]
    c = make(capacity=cap, learners=ids, directory=SlowDirectory())
    nodes = [c.new_node() for _ in range(4)]
    barrier = threading.Barrier(n)

    def go(i):
        barrier.wait()
        c.enroll(ids[i], svc=nodes[i % 4])
        c.enroll(ids[i], svc=nodes[(i + 1) % 4])    # replay via a different node

    run_all(go, range(n))
    enrolled, waitlist = c.snap()
    assert len(enrolled) == cap and len(waitlist) == n - cap
    assert len(set(enrolled) | set(waitlist)) == n
    c.check()
    # events are consistent with state: exactly one terminal event per learner
    ev = c.events()
    assert sum(1 for t, _ in ev if t == "LEARNER_ENROLLED") == cap
    assert sum(1 for t, _ in ev if t == "LEARNER_WAITLISTED") == n - cap
