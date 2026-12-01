# ADR-002 Concurrency: serialise writers per offering inside one DB transaction
**Status:** Accepted
**Context:** Capacity/waitlist is a check-then-act invariant over shared state; must hold across threads **and app nodes**.
**Decision:** One short transaction per command that takes the write lock first (`BEGIN IMMEDIATE`; Postgres: `FOR UPDATE` on the offering row), then reads, applies the aggregate, writes, commits.
**Alternatives:** (a) process-local lock — fails with >1 node; (b) optimistic version column + retry — good at low contention, retry storms on a hot offering; (c) per-offering message queue with single consumer — best at extreme load, more infrastructure (kept as the scale-up path); (d) SERIALIZABLE isolation — works but pushes retry logic everywhere.
**Consequences:** + simple, strongly consistent; + contention limited to one offering; − hot offering throughput bounded by commit latency (~600 tx/s measured on SQLite sandbox).
