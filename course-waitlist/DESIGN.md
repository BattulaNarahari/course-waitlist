# Architecture & Design Specification — Course Enrollment Waitlist Slice

| | |
|---|---|
| **Status** | Implemented slice + production evolution path |
| **Scope** | Enroll / drop / FIFO promotion for **one course offering** |
| **Style** | Hexagonal (ports & adapters), single aggregate, transactional outbox |
| **Decisions** | `docs/adr/ADR-001 … ADR-006` |

## 1. Purpose, scope and explicit non-goals
Deliver a *reliable service slice* whose correctness does not depend on being single-process,
single-threaded or perfectly-behaved dependencies. The implementation is deliberately small; the
architecture shows how it grows without redesign.

**In scope:** enrollment, waitlisting, drop, FIFO promotion, prerequisite rule, durable store,
event emission, concurrency control, failure behaviour, test evidence.
**Out of scope (per brief):** UI, catalog, payments, identity, multi-term, deployment, policy engine.
They appear only as *seams* (ports) so nothing here blocks them.

## 2. Architecture overview
```mermaid
flowchart LR
  subgraph Callers
    API["Delivery layer (REST/CLI)\n— not built, contract in §6 —"]
  end
  subgraph Application["Application core"]
    SVC["RegistrationService\n(1 txn per command)"]
    DOM["Offering aggregate\n(pure domain rules I1–I4)"]
    SVC --> DOM
  end
  subgraph Ports
    P1(["OfferingRepository"])
    P2(["LearnerDirectory"])
  end
  subgraph Adapters
    A1["InMemory repo\n(tests / reference)"]
    A2["SQLite repo\n(constraints + triggers,\nBEGIN IMMEDIATE, outbox)"]
    A3["InMemory directory\n(stub for transcript svc)"]
  end
  API --> SVC
  SVC --> P1 & P2
  P1 -.-> A1 & A2
  P2 -.-> A3
  A2 --> OUT[("outbox table")] -.->|"future relay"| BUS[["Event bus / notifications"]]
```
* **Domain** (`domain.py`) is pure: no I/O, locks or clocks → trivially unit-testable, portable to any store.
* **Application service** (`service.py`) owns orchestration only: validate → open transaction → ask
  directory → call aggregate → record events → commit.
* **Ports** (`ports.py`) are the only things the core knows about its environment.
* **Adapters** are replaceable; one **contract test-suite runs against every adapter** (see §11).

## 3. Quality attributes (what the design optimises, and the evidence)
| Attribute | Target | How addressed | Evidence |
|---|---|---|---|
| **Correctness** | Capacity never exceeded; no duplicates; strict FIFO | Aggregate invariants + DB constraints (§4) | 80 tests; 8 mutants killed (AI record) |
| **Consistency** | Linearisable per offering | One serialised transaction per command | concurrency + multi-node tests |
| **Availability / resilience** | Dependency outage must not corrupt state or lose a learner's place | Fail-closed enroll, fail-soft promotion + reconciliation (§8) | `test_resilience.py` |
| **Idempotency** | Client retries are safe | State-based idempotency; `ALREADY_*`, `NOT_REGISTERED` are success-equivalent | contract tests |
| **Auditability** | Every state change explainable | Transactional outbox, written atomically with state | event tests |
| **Evolvability** | Swap store, add API/bus without touching rules | Ports & adapters; adapter equivalence tests | `test_equivalence.py` |
| **Performance** | Interactive (<100 ms p99) at registration-day peaks | Short txns; contention confined to one offering (§10) | benchmark below |
| **Operability** | Diagnosable | Typed result codes, events, planned metrics (§9) | — |

## 4. Domain model, invariants and *where each is enforced*
Aggregate: `Offering{offering_id, capacity, prerequisites, enrolled[], waitlist[]}` — the transaction/consistency boundary.

| # | Invariant | Domain | Database (SQLite adapter) | Test |
|---|---|---|---|---|
| I1 | `|enrolled| ≤ capacity` | `enroll` checks seats | trigger `enrollment_capacity` | contract, DB-bypass test |
| I2 | No duplicate enrollment / waitlist rows | membership checks | PRIMARY KEY (offering, learner) | duplicate tests, DB test |
| I3 | Learner never both enrolled **and** waitlisted | checked in `enroll` | two `BEFORE INSERT` triggers | DB test |
| I4 | A free seat never coexists with an *eligible* waiter (after any command) | `drop` promotes; `refresh` reconciles | — (needs external eligibility) | `check_invariants(is_eligible)` |
| I5 | Waitlist order = arrival order; promotion removes only the chosen entry | list semantics | `position` + `UNIQUE(offering, position)` | FIFO, mid-queue removal tests |
| I6 | State change and its events commit atomically | `Transaction.emit` | single txn incl. outbox insert | rollback + event tests |

Defence in depth: I1–I3 and I5 hold **even if application code is buggy or bypassed**; I4 is the only
invariant that depends on an external system and therefore has a reconciliation path.

## 5. Policies and assumptions (stated per brief)
| | Decision |
|---|---|
| **P1 Prerequisite rule** | Eligible iff *all* prerequisite course codes ⊆ learner's completed courses. Unknown learner ⇒ ineligible. Single hard-coded rule, not a policy engine. |
| **P2 Ineligible at promotion time** | **Skipped but retained** with original position; re-evaluated on every later seat opening / `refresh_waitlist`. (ADR-003) |
| **P3 Ineligible at request time** | Rejected `PREREQUISITE_NOT_MET`; **never** enrolled or waitlisted (cannot be promoted anyway; avoids phantom queue). |
| **P4 Drop semantics** | Drop of enrolled ⇒ free one seat, promote ≤ 1. Drop of waitlisted ⇒ leave queue (no promotion). Not registered ⇒ no-op `NOT_REGISTERED`. Re-joining after leaving goes to the **back** of the queue. |
| **P5 Free seat + ineligible-only queue** | A newly arriving eligible learner may take the seat (the waiters cannot). |
| **P6 Eligibility freshness** | Evaluated at enroll and promotion time only; enrolled learners are not re-validated later. |

## 6. Interface contract (delivery layer not built; contract is stable)
Core operations return a typed `Result{status, message, learner_id, promoted_learner_id, waitlist_position, promotion_deferred}` and **never raise for expected failures**.

| Operation | Result status | Suggested HTTP |
|---|---|---|
| `POST /offerings/{id}/enrollments {learnerId}` | `ENROLLED` | 201 |
| | `WAITLISTED` (+position) | 202 |
| | `ALREADY_ENROLLED` / `ALREADY_WAITLISTED` | 200 (idempotent replay) |
| | `PREREQUISITE_NOT_MET` | 422 |
| | `UNKNOWN_LEARNER` / `OFFERING_NOT_FOUND` | 404 |
| | `INVALID_REQUEST` | 400 |
| | `ELIGIBILITY_UNAVAILABLE` | 503 + `Retry-After` |
| `DELETE /offerings/{id}/enrollments/{learnerId}` | `DROPPED` (+promoted, +`promotionDeferred`) | 200 |
| | `REMOVED_FROM_WAITLIST` | 200 |
| | `NOT_REGISTERED` | 200 (idempotent) |
| `POST /offerings/{id}/waitlist:refresh` (system reconciliation job) | list of promoted | 200 |

The domain is **role-agnostic**: every learner uses the same enroll/drop operations and the same rules. Any access control (who may call the API) belongs to the surrounding platform and is out of scope; `refresh` is a system reconciliation operation, not a user-facing role.

## 7. Key flow — drop with promotion
```mermaid
sequenceDiagram
  participant C as Caller
  participant S as RegistrationService
  participant R as Repository (txn)
  participant O as Offering aggregate
  participant D as LearnerDirectory
  C->>S: drop(offering, learner)
  S->>R: BEGIN IMMEDIATE (lock offering writers)
  R-->>S: Transaction{offering}
  S->>O: drop(learner, is_eligible)
  O->>O: remove learner, free seat
  loop waiters in FIFO order until one eligible
    O->>D: completed_courses(waiter)
    D-->>O: courses / unknown / (outage → defer)
  end
  O-->>S: Result + events [DROPPED, PROMOTED]
  S->>R: emit(events); commit
  R-->>S: state + outbox written atomically
  S-->>C: DROPPED, promoted=<id>
```

## 8. Failure modes and degradation
| Failure | Behaviour | Why |
|---|---|---|
| Directory down during **enroll** | `ELIGIBILITY_UNAVAILABLE`, txn rolled back, no state/events | Fail **closed**: never admit someone unverified. Retry-safe. |
| Directory down during **drop** | Drop commits; promotion **deferred** (`PROMOTION_DEFERRED` event); queue untouched | The dropper's intent must not fail because of someone else's eligibility; skipping waiters would break FIFO. Healed by `refresh_waitlist`. |
| Exception mid-command | Full rollback (state **and** events) | Unit of work |
| Duplicate / replayed request (client or LB retry) | Same final state, `ALREADY_*` | State-based idempotency, even across app nodes |
| Two app nodes race | Serialised by DB write lock | `BEGIN IMMEDIATE`; verified by multi-node test |
| App crash after commit, before notification | Event is in outbox; relay delivers later (at-least-once) | Outbox pattern |
| Direct DB tampering / app bug | Constraints/triggers abort the write | Defence in depth |
| Lock wait too long | SQLite busy-timeout (30 s) surfaces an error; callers should retry | Tunable; Postgres: `lock_timeout` |

## 9. Security, privacy, observability (design-level; not built)
* **Privacy:** only opaque `learner_id` stored — no names/emails; prompts and fixtures contain no real data.
* **No role logic in the domain:** the rules apply identically to all learners; caller identification, if needed, is handled outside this slice. Audit trail = outbox.
* **Metrics to export:** command rate by `status`, txn latency, lock-wait time, waitlist depth,
  promotion-deferred count, outbox lag. **Alerts:** deferred promotions > 0 for > N min; outbox lag.
* **Tracing:** propagate a request id into events' `detail`.

## 10. Scalability and evolution path
Measured on the SQLite adapter in this sandbox (indicative, fsync-bound, not a production number):

| Backend | threads | enroll tx/s |
|---|---|---|
| in-memory | 1 / 8 | ≈ 124k / 126k |
| SQLite (WAL, file) | 1 / 8 | ≈ 560 / 650 |

Throughput is flat as threads grow — the expected signature of **per-offering serialisation**. That is a
*feature*: one hot offering is limited by commit latency, other offerings are unaffected.

| Concern | Path |
|---|---|
| Production store | Postgres: same schema; `SELECT … FROM offering WHERE id=$1 FOR UPDATE` replaces `BEGIN IMMEDIATE`; keep the unique constraints; triggers → `CHECK`/deferred constraint or rely on the row lock. |
| Registration-day stampede on one offering | Cheap pre-check + rate limiting at the edge; optional per-offering command queue (single consumer) to turn lock contention into ordered processing; read-through cache of seat count for the UI only. |
| Many offerings | Naturally sharded by `offering_id` — no cross-offering transactions exist. |
| Event delivery | Outbox relay (poller / CDC) → bus; consumers dedupe on outbox `id`. |
| Eligibility dependency latency | Today called inside the txn (simple, consistent). If slow: prefetch for the first *k* waiters before locking, then re-verify cheaply; or cache with short TTL. Trade-off: staleness vs lock-hold time. |
| Reconciliation | Scheduler calls `refresh_waitlist` (idempotent) and on directory "records changed" events. |
| Multi-offering / multi-term, waitlist caps, seat-offer windows | New aggregate fields / policy objects; ports unchanged. |

## 11. Verification strategy
* **Contract suite** parametrised over memory + SQLite adapters (one behaviour spec, many implementations).
* **Model-based equivalence test:** 8 seeded random 250-step sequences must produce identical results/state/events on both adapters and never break I1–I3.
* **Concurrency:** same-process threads, slow directory to widen race windows, and **multi-node** (independent repo instances on one DB file).
* **Mutation checks** (8 deliberate bugs, all detected) — see `AI_USE_RECORD.md`.

## 12. Risks and open questions
| Risk | Impact | Mitigation / owner action |
|---|---|---|
| Eligibility call inside txn | Lock hold time ↑ if directory slow | §10 prefetch/cache; set client timeouts (not implemented) |
| SQLite is single-writer, file-local | Not a prod target | Postgres adapter via same port |
| Eligibility not re-checked for enrolled learners (P6) | Learner may remain after transcript correction | Business decision; event-driven revalidation later |
| Policy P2/P3 may differ from business expectation | Re-work of 2 methods | Isolated in `Offering.enroll/promote_one`; ADR-003 records alternatives |
| Outbox relay not built | Events not delivered yet | Table + atomicity done; relay is a small poller |
| Concurrency tests are timing-based | Cannot prove absence of races | Mutation-validated; DB constraints back-stop |
