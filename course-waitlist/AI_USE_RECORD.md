# AI Prompt and Use Record

**Tool:** Gemini Enterprise or OpenAI GPT, Claude (Anthropic), claude.ai chat, used as an engineering assistant.
**Privacy:** no credentials, secrets, real learner data or employer-confidential material were used. All learner IDs are synthetic.
 

## Prompt log

### P1 — Initial implementation
**Prompt (summary):** Attached the assessment brief; asked to complete it per the instructions and provide a GitHub-ready submission.
**Response (summary):** No starter supplied ⇒ fallback. Produced a single `CourseOffering` class (list-based state, one `RLock`), 26 tests, README/DESIGN/AI record.
**Decision:** Accepted as a baseline; **superseded by P4** (see below).
**Verification:** 26 tests passing; 3 mutants (LIFO, capacity off-by-one, lock removal).

### P2 — Self-review of iteration 1
| # | Finding | Decision |
|---|---|---|
| 1 | Vacuous assertion (`... or True`) in `check_invariants` | **Edited** — replaced with real invariant I4 |
| 2 | Tests reached into private state of the records stub | **Edited** — public `remove_completed` |
| 3 | Concurrency test still passed with the lock removed (GIL; check/append adjacent) | **Edited** — added slow-lookup + same-learner double-request test; now fails without lock |
| 4 | First attempt at that test (one thread per learner) *still* passed without lock | **Rejected/replaced** — the race is between the duplicate-check and append |
| 5 | Waitlist ineligible learners at request time | **Rejected** (can never be promoted) |
| 6 | Drop ineligible waiters from queue when skipped | **Rejected** (destroys place; ADR-003) |

### P3 — Tooling hiccup (recorded for transparency)
First scaffold command failed: `sh` doesn't expand `{src,tests}` brace syntax ⇒ no files written, stray `{src` dir. Recreated explicitly; stray dir deleted.

### P4 — Raise the architectural maturity of the solution
**Prompt (verbatim):** "this is Solution Architect role.. make sure it is maturity accordingly"
**AI interpretation:** the assessment is for an architect-level evaluation, so the solution should show architecture-level thinking: boundaries, durable persistence, concurrency that holds across nodes, failure behaviour, recorded decisions, evolution path — while respecting the brief's scope boundaries (no frontend/deployment/catalog/policy engine).
**Changes made (all accepted unless noted):**
| Area | Change | Informed |
|---|---|---|
| Structure | Pure domain aggregate + application service + ports + adapters (ADR-001) | `domain.py`, `ports.py`, `service.py` |
| Persistence | SQLite adapter, per-command transaction, `BEGIN IMMEDIATE`, constraints + triggers (ADR-002, 006) | `adapters/sqlite.py` |
| Events | Transactional outbox (ADR-004) | `Event`, `outbox` table |
| Resilience | Fail-closed enroll / fail-soft promotion + `refresh_waitlist` (ADR-005) | `service.py` |
| Docs | DESIGN.md rewritten as architecture spec (diagrams, NFRs, invariant-to-enforcement matrix, failure modes, scaling path, risks); 6 ADRs | `DESIGN.md`, `docs/adr` |
| Tests | 26 → 80: contract suite on both adapters, resilience, DB-bypass, multi-node concurrency, model-based equivalence | `tests/` |
| **Rejected (scope)** | REST/FastAPI layer, Postgres/Docker, Kafka relay, access control, metrics code, policy engine — documented as seams/evolution only | `DESIGN.md` §6, §9, §10 |

**Issues found in AI output during this iteration**
1. Equivalence test applied random eligibility changes *per adapter* (different dice rolls) → 8 false failures. **Edited:** decide once, apply to both. (Test bug, not a product bug.)
2. First "ineligible-removed" mutant was an *equivalent mutant* (a refactor, not a behaviour change) and "survived". **Replaced** with a real mutant; it was then killed. Illustrates that surviving mutants must be analysed, not assumed to be test gaps.

## Verification evidence
```
python -m pytest -q    -> 80 passed
PYTHONPATH=src python -m waitlist.demo    -> expected enroll / waitlist / promote / outbox output
```
**Mutation testing** (temporarily edit source, run full suite, revert; suite re-run green afterwards: 80 passed)

| Mutant | Layer | Result |
|---|---|---|
| M1 promote from back of queue (LIFO) | domain | 5 tests fail ✔ |
| M2 capacity off-by-one | domain | 35 fail ✔ |
| M3′ ineligible waiters dropped from queue | domain | 6 fail ✔ (M3 original was an equivalent mutant) |
| M4 memory repo: lock removed | adapter | 2 fail ✔ |
| M5 memory repo: commit even if block raises | adapter | 1 fail ✔ |
| M6 sqlite: `BEGIN` instead of `BEGIN IMMEDIATE` | adapter | 4 fail ✔ |
| M7 sqlite: triggers removed | adapter | 2 fail ✔ |
| M8 fail-open on eligibility outage | service | 4 fail ✔ |

**Acceptance criteria → tests**
| AC | Primary tests |
|---|---|
| 1 capacity available | `test_enroll_when_capacity_available` |
| 2 full / duplicates | `test_full_course_joins_waitlist_with_position`, `test_duplicate_requests_create_no_duplicate_records`, `test_duplicate_request_does_not_call_directory` |
| 3 FIFO promotion | `test_drop_promotes_earliest_waitlisted`, `test_drop_with_empty_waitlist_frees_seat` |
| 4 ineligible handling | `test_prerequisite_failure_*`, `test_all_prerequisites_required`, `test_ineligible_at_front_is_skipped_but_keeps_position`, `test_refresh_waitlist_*` |
| 5 invalid / repeated | `test_repeated_drop_*`, `test_drop_never_registered_learner`, `test_invalid_learner_ids`, `test_unknown_offering`, `test_invalid_capacity`, resilience + rollback tests |
| 6 tests incl. concurrency | `tests/test_concurrency.py` (4), `test_sqlite_adapter.py` (5), `test_equivalence.py` (8 seeds) |
| 7 AI record | this file |





