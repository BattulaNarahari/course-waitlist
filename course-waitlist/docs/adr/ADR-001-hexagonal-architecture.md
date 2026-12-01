# ADR-001 Hexagonal (ports & adapters) with a pure domain aggregate
**Status:** Accepted
**Context:** Must be runnable without a starter, yet credible for production (different store, API, bus later).
**Decision:** Pure `Offering` aggregate; `RegistrationService` orchestrates; `OfferingRepository` and `LearnerDirectory` are ports; memory and SQLite adapters.
**Alternatives:** (a) single class holding list + lock (first iteration) — simple but couples rules, locking and storage; (b) full DDD/CQRS — disproportionate for the slice.
**Consequences:** + rules testable without I/O; + one contract suite for all adapters; − more files than a minimal solution (accepted for evolvability).
