# ADR-004 Domain events via transactional outbox
**Status:** Accepted
**Context:** Promotions must be communicated (notification, audit) without dual-write inconsistency.
**Decision:** Commands emit `Event`s into the same transaction as the state change (`outbox` table). A relay (not built) publishes at-least-once.
**Alternatives:** publish directly after commit (loses events on crash); publish before commit (phantom events); no events (no audit/notification path).
**Consequences:** + atomic state+event (tested); + free audit log; − consumers must be idempotent; relay is follow-up work.
