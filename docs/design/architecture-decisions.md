# Architecture decisions

Status: decided · Backend language: Python · Rule ids (P5, C10, V20…) point to [core-capabilities.md](../specs/core-capabilities.md).

This page summarises the decisions made on the architecture of the service.

## Decisions

| # | Area | Decision | Why |
|---|---|---|---|
| 1 | Database | **PostgreSQL**, with `jsonb` for document-shaped data (Rubrics, grading results, gap snapshot) | An internal API that returns fine-grained data, with no high-volume need. Relational tables give more freedom as the product changes. Worklog [D3](../../.worklog/README.md). |
| 2 | Learning path storage | **Current-state tables + revision number.** Steps are updated in place and keep stable ids. | The simplest model that meets C10. Old revisions can't be read back. |
| 3 | Concurrent writes | **Pessimistic locking.** Every write for a user locks that user's row first. | Makes all-or-nothing writes (P5, C10) and erasure vs. a late grading result safe by construction. |
| 4 | Background jobs | **Procrastinate** (task queue on PostgreSQL) | Durable, with retries and scheduling, on the database we already run. Covers grading, regrading pending checks (V20) and question generation (V4). |
| 5 | LLM layer | **pydantic-ai** | Works with any model provider and gives typed, validated outputs. |
| 6 | Skill Graph | **JSON file loaded at startup into immutable in-memory objects** | The graph is small and never changes at runtime. Gap and path stay pure functions that are easy to test. |
| 7 | API and data access | **FastAPI + SQLAlchemy 2 + Alembic** | The mainstream, idiomatic Python stack. |
| 8 | Evidence matching (V10.2) | **rapidfuzz** | Fast fuzzy matching that also gives the position of the quote for highlighting. |
| 9 | Idempotency keys | **Removed from the API spec** | The benefit didn't outweigh the complexity. Callers read the state before retrying a call. |

## To settle while building

- **Saving a submit and queueing its grading together.** Check whether Procrastinate can queue a job in the same transaction as the SQLAlchemy session. If it can't, a periodic task re-queues checks stuck in `grading` or `pending`, so no submit is lost (AV10).
- **Growing intervals for regrading (V20).** Use either a Procrastinate retry strategy with exponential wait, or re-queue each attempt for a later time.
- **One grading retry (V11).** Configure pydantic-ai to retry invalid output exactly once, and run the evidence check as an output validator. Retries for a missing response (V18) are set separately.
