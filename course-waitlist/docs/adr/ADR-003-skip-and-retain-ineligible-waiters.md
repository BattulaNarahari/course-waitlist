# ADR-003 Ineligible learner at the front of the queue is skipped but retained
**Status:** Accepted (assumption required by the brief)
**Decision:** On promotion, scan the queue in order and promote the earliest *eligible* learner; ineligible waiters keep their place. At request time ineligible learners are rejected, not queued.
**Alternatives:** (a) remove ineligible waiters — silently destroys a place if the cause is transient (late transcript); (b) block the queue until the head is eligible (strict head-of-line) — one bad record starves everyone; (c) move to back — arbitrary penalty.
**Consequences:** + fair and live; + deterministic; − a long-ineligible waiter is scanned every time (O(n)); mitigated by queue caps/cleanup (future). **Revisit** if the business wants expiry of ineligible waiters.
