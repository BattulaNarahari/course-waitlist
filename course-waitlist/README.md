# Course Waitlist — AI-Assisted Engineering Assessment 

Enrollment, drop and FIFO waitlist promotion for **one course offering**, built as a small
hexagonal service with a durable, transactional store. No starter project was supplied, so this
uses the permitted fallback (service + in-memory/SQLite stores, no frontend, no deployment).

**Start here:** [`DESIGN.md`](DESIGN.md) (architecture) → [`docs/adr/`](docs/adr) (decisions) → [`AI_USE_RECORD.md`](AI_USE_RECORD.md).

## Setup & run (Python 3.8+, stdlib only; pytest for tests)
```bash
python -m venv .venv && source .venv/bin/activate
pip install pytest
python -m pytest -v                       # 80 tests, ~8 s, runs every behaviour on BOTH adapters
PYTHONPATH=src python -m waitlist.demo    # walkthrough on a real SQLite file
```

## Layout
```
src/waitlist/
  domain.py            pure Offering aggregate, invariants, result/event types
  ports.py             OfferingRepository, LearnerDirectory, Transaction, errors
  service.py           RegistrationService (one transaction per command)
  adapters/memory.py   in-memory repo + learner directory stub
  adapters/sqlite.py   SQLite repo: BEGIN IMMEDIATE, constraints/triggers, transactional outbox
tests/
  test_contract.py     acceptance criteria 1–5 + events (runs on memory AND sqlite)
  test_resilience.py   dependency outage, rollback atomicity
  test_sqlite_adapter.py  DB enforces invariants even if the app is bypassed; restart durability
  test_concurrency.py  threads, slow dependency, multiple app nodes on one store
  test_equivalence.py  seeded random sequences: both adapters identical, invariants hold
docs/adr/              6 architecture decision records
```

## Policy summary (full detail in DESIGN.md §5)
* Eligible = completed **all** prerequisites. Ineligible at request time → rejected, never queued.
* Ineligible when their turn comes → **skipped but keeps position**; promotion = earliest *eligible* waiter.
* Drop/duplicate requests are idempotent; invalid input returns typed results, never corrupts state.
* Eligibility service down: enroll **fails closed**; drop **succeeds** and promotion is **deferred** then reconciled.

## Known limitations / follow-up risks
1. SQLite is single-writer and file-local — a demonstrator for the transactional pattern; production path is Postgres via the same port (DESIGN §10).
2. Eligibility is checked inside the transaction; a slow directory lengthens lock hold time (prefetch/cache option in DESIGN §10).
3. Eligibility isn't re-validated for already-enrolled learners; no event hook auto-triggers `refresh_waitlist` (a scheduler/consumer is needed).
4. Outbox relay, REST/CLI delivery layer, access control, metrics and deployment are designed but intentionally **not built** (scope boundary).
5. Concurrency tests are timing-based; they are mutation-validated and backed by DB constraints but cannot prove absence of races.
6. Throughput figures are from a local sandbox and indicative only.
