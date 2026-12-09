# Architecture decisions

Status: decided · Backend language: Python · Rule ids (P5, C10, V20…) point to [core-capabilities.md](../specs/core-capabilities.md).

This page summarises the decisions made on the architecture of the service.

## Decisions

| # | Area | Decision | Why |
|---|---|---|---|
| 1 | Database | **PostgreSQL**, with `jsonb` for document-shaped data (Rubrics, grading results, gap snapshot) | An internal API that returns fine-grained data, with no high-volume need. Relational tables give more freedom as the product changes. Worklog [D3](../../.worklog/README.md). |
| 2 | Learning path storage | **Current-state tables + revision number.** Steps are updated in place and keep stable ids. | The simplest model that meets C10. Old revisions can't be read back. |
| 3 | Concurrent writes | **Pessimistic locking.** Every write for a user locks that user's row first. | Makes all-or-nothing writes (P5, C10) and erasure vs. a late grading result safe by construction. |
| 4 | Background jobs | **Procrastinate** (task queue on PostgreSQL) | Durable, with retries and scheduling, on the database we already run. Covers grading and regrading pending checks (V20). Question generation (V4) is not a job: an operator runs it as a command. |
| 5 | LLM layer | **pydantic-ai** | Works with any model provider and gives typed, validated outputs. |
| 6 | Skill Graph | **JSON file loaded at startup into immutable in-memory objects** | The graph is small and never changes at runtime. Gap and path stay pure functions that are easy to test. |
| 7 | API and data access | **FastAPI + SQLAlchemy 2 + Alembic** | The mainstream, idiomatic Python stack. |
| 8 | Evidence matching (V10.2) | **rapidfuzz** | Fast fuzzy matching that also gives the position of the quote for highlighting. |
| 9 | Idempotency keys | **Removed from the API spec** | The benefit didn't outweigh the complexity. Callers read the state before retrying a call. |

## Settled while building

- **Saving a submit and queueing its grading together.** Procrastinate queues the grading job on the SQLAlchemy session's own connection, so the submit and its job commit or roll back together and no submit is lost (AV10). A small periodic task only requeues jobs whose worker died mid-run.
- **Growing intervals for regrading (V20).** One job per skill check, with a Procrastinate retry strategy: exponential wait with a cap and jitter, and no limit on attempts. The job survives restarts because it lives in the database.
- **One grading retry (V11).** pydantic-ai retries invalid output exactly once, with the validation errors from our own pure checks. Retries for a missing response (V18) are set separately.
- **Worker.** The Procrastinate worker runs inside the API process by default, so one command runs the whole service locally. A setting turns it off: queued jobs then wait for a process that does run the worker, such as another replica.
