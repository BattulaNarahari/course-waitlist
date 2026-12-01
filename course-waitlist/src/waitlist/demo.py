"""PYTHONPATH=src python -m waitlist.demo   (uses an on-disk SQLite file in a temp dir)"""
import os, tempfile
from waitlist import InMemoryLearnerDirectory, RegistrationService, SqliteOfferingRepository

d = InMemoryLearnerDirectory()
for n in ("ana", "ben", "cy", "dee"):
    d.register(n, ["CS101"])
d.register("eve", [])
repo = SqliteOfferingRepository(os.path.join(tempfile.mkdtemp(), "demo.db"))
repo.create_offering("CS201", capacity=2, prerequisites=["CS101"])
svc = RegistrationService(repo, d)
for who in ("ana", "ben", "cy", "dee", "eve", "ana"):
    r = svc.enroll("CS201", who); print(f"enroll {who:4} -> {r.status.value:22} {r.message}")
r = svc.drop("CS201", "ana"); print("drop ana  ->", r.status.value, "|", r.message)
print("state     ->", svc.snapshot("CS201"))
print("outbox    ->", [(e.type.value, e.learner_id) for e in repo.outbox("CS201")])
