# Go Beyond Your Stack

Go Beyond Your Stack is an internal API service that takes a developer's current skills and a goal and returns a personal learning path. It is meant to be used by other services that own user data and have a UI.

## Stack and commands

Python 3.13, uv, FastAPI, SQLAlchemy 2 + Alembic, PostgreSQL, Procrastinate, pydantic-ai. Code lives in `src/go_beyond_your_stack/`, tests in `tests/`.

- `make dev`: install all deps and the git hooks (prek)
- `make format`: format and auto-fix
- `make lint`: ruff format check, ruff check, ty check
- `make test`: pytest (coverage must be at least 80%)

Use `uv add` / `uv run`, never pip. Run `make lint test` before you say a change is done.


## API Architecture

- **Vertical slices.** One package per feature slice in `docs/specs/api.md` §3. Each slice owns its router, models, schemas and logic. Dependencies between slices go one way, through plain functions.
- **Functional core.** Business rules are pure functions, unit-tested without a database. I/O stays at the edges.
- **Transaction scripts.** Each write use case is one transaction. It takes the user's row lock first (see `docs/design/architecture-decisions.md`) and returns the response it builds.
- **Explicit state machines** for lifecycles such as steps and skill checks.
- **CQS.** Reads select directly into Pydantic views, separate from the write code.
- **Predictable names.** Every slice uses the same few role-named files. Pure rules are named after `GLOSSARY.md` terms. Avoid vague names, and keep a file name meaning the same thing in every slice.
- **Plain, idiomatic Python:** no message bus, mediator, DI container, repositories or base-class hierarchies.
- Errors follow the Problem Details conventions in `docs/specs/api.md` §2.2.

## API testing strategy

A practical pyramid on plain pytest: test behaviour through public seams, not implementation details. Every test is fast, deterministic, isolated and safe to run in parallel (`pytest-xdist`).

- **Unit tests (the base, most tests).** Cover the functional core: gap, path, state machines, Rubric and evidence rules, Problem Details mapping. Pure functions, no database, no mocks; build inputs with small factory functions and a tiny Skill Graph fixture. Prefer table-driven `parametrize`; use property-based tests (Hypothesis) for invariants such as "a path never puts a step before its prerequisites".
- **Integration tests (the middle).** Cover each transaction script and read query against a real PostgreSQL with Alembic migrations applied, never SQLite or a mocked session. Check persisted state, constraints, row locking and that a failed write leaves nothing behind.
- **API tests (the top, per slice).** Call endpoints over HTTP through the ASGI app (`httpx`). Treat them as contract tests: status codes, response shapes, pagination and Problem Details for every documented error. Cover the happy path and each refusal rule once; leave combinations to unit tests.
- **End-to-end smoke (very few).** One or two journeys across slices: skills → goal → path → skill check → graded → path updated, and erasure.
- **Isolation for parallel runs.** Each xdist worker gets its own database, created once per session. Each test runs in a transaction that is rolled back, or uses a fresh random `userId`; no test depends on another test's data or on order. Tests that must commit (concurrency, background jobs) clean up after themselves.
- **No real network, no real LLM.** Replace the model with pydantic-ai's `TestModel`/`FunctionModel` and block real model requests in tests. Run Procrastinate tasks in-process with its in-memory connector, or call the task function directly. LLM output quality is measured by evals, not by this suite.
- **Determinism.** Inject the clock and random sources at the edges instead of patching. No `sleep` and no timing assertions; test concurrency with explicit locks and transactions, not races.
- **Fixtures.** Shared fixtures live in `conftest.py` at the narrowest level that needs them. Keep them explicit and small, and prefer factories over large shared datasets.
- **Coverage is a floor, not a goal.** Keep it at 80% or higher, with branch coverage, but judge tests by the rules they pin down. Every bug fix adds a test that fails without the fix.

## AI-powered skill check

A Skill Check tests one increment (a skill at a level) of the user's path with questions from the Question Bank. Passing it records a Verification and marks the increment's steps done. The code is the `skill_checks/` slice.

- **The LLM judges, the code decides.** The model only says whether an answer meets each Rubric Criterion, with a quote as evidence. Code checks that output and computes every score and verdict. Don't put a rule in the prompt if code can enforce it.
- **The answer is untrusted.** It reaches the model as delimited data, and evidence must be found in the answer.
- **An outage is not a grade.** When the LLM is unavailable the check waits and is graded later. It never fails a user.
- **Questions are generated, then validated** by the `fill-question-bank` command before they are stored.
- **Tests never call a real model.** Changes to prompts, models or grading checks are measured by the eval below.

### Eval methodology

The grader's quality is measured by the offline eval in `evals/` (`uv run python -m evals`, see the README), not by the test suite. It calls the real `make_grader` on labelled answers, so it measures what ships.

- **When to run it.** Any change to the grading prompt, the output schema, the code's checks on Judgements, the model or its settings is a guess until you run `run grader --label <name> --reps 2` and `compare baseline <name>`. Report the comparison with the change. Runs cost real money: say what a run will cost and get the user's go-ahead first.
- **What counts as a regression.** A metric that `compare` calls "worse". `false_met_rate` matters most: it hands out unearned Verifications. `repeat_agreement` must stay at 95% or more (AV11).
- **The baseline** in `evals/baselines/grader/` is committed. Promote a new one only when the user accepts the change it measures, in the same commit as that change.
- **Labels are the ground truth, not the grader.** Never change a label, an answer or a question to make a run look better. When a run disagrees with a label, read the trace in `evals/runs/grader/<run>/traces/`; if the label is the one that is wrong, show the user and fix it only with their approval. Any dataset change changes the dataset hash, and runs on different hashes are compared only on the answers they share.
- **Writing cases.** Compose answers from per-criterion fragments so the labels follow mechanically. Use a fragment for a Criterion that builds on another one only where the other is met or stated wrongly, so that no label depends on what an answer merely implies. Hand-labelled answers (injection, formatting, keyword lists) get a `note`. Run `render` after every edit and have the user review `grader_cases.md`.
- **Failures are not scores.** An outage, a timeout, a cut-off or a refusal goes to `errors.jsonl` or is counted apart. Never score it as a wrong grading, and never drop it silently.
- **Tests for the harness** live in `tests/unit/evals/` and use stub models. They never call a real LLM.

## Work log (`.worklog/README.md`)

- The work log is for **humans** (reviewers and judges), not agents. Write it in a natural, conversational tone, the way you'd explain the decision to a colleague: plain words, short sentences, no code-level detail.
- Log only **significant** decisions: real choices between alternatives that shape the product, API, data model, architecture or tooling. Not routine steps, small edits, renames or wording fixes.
- **Never add or edit a worklog entry on your own.** When you think a significant decision was just made, say so briefly, propose the entry (ID, title, the fields from the template) and ask for approval. Write it only after the user approves.
- Follow the format and rules in `.worklog/README.md`: sequential IDs (`D1`, `D2`, …), log the decision in or before the first commit that carries it out, and tag those commits with a `Decision: Dn` trailer.
- Never squash, rebase or force-push shared history: it breaks the worklog's links to commits.
