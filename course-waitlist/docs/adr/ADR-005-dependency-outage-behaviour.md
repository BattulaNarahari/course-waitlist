# ADR-005 Eligibility-service outage: fail closed on enroll, fail soft on promotion
**Status:** Accepted
**Decision:** `enroll` → `ELIGIBILITY_UNAVAILABLE` (503), state untouched. `drop` → commit the drop, **defer** promotion, emit `PROMOTION_DEFERRED`; reconciled by idempotent `refresh_waitlist`.
**Alternatives:** fail open (admits unverified learners — integrity risk); fail the drop too (punishes the dropper, holds seat in limbo); skip unreachable waiters (breaks FIFO fairness).
**Consequences:** + never wrong, always recoverable; − seat may sit idle until reconciliation → alert on deferred promotions.
