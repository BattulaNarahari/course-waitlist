# ADR-006 Enforce structural invariants in the database as well as the domain
**Status:** Accepted
**Decision:** PK/UNIQUE for duplicates and order; triggers for capacity and enrolled-xor-waitlisted. Domain checks remain primary (for good error codes); the DB guarantees safety if code is wrong, bypassed, or a second writer appears.
**Alternatives:** domain-only enforcement (single point of failure); DB-only (opaque errors, logic split across layers).
**Consequences:** + proven by tests that bypass the application; − triggers are SQLite-specific syntax (Postgres: deferred constraints / row lock) — adapter-local concern.
