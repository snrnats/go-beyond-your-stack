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
TBD

## API testing strategy
TBD

## AI-powered skill check
TBD

### Eval methodology
TBD

## Work log (`.worklog/README.md`)

- Log only **significant** decisions: real choices between alternatives that shape the product, API, data model, architecture or tooling. Not routine steps, small edits, renames or wording fixes.
- **Never add or edit a worklog entry on your own.** When you think a significant decision was just made, say so briefly, propose the entry (ID, title, the fields from the template) and ask for approval. Write it only after the user approves.
- Follow the format and rules in `.worklog/README.md`: sequential IDs (`D1`, `D2`, …), log the decision in or before the first commit that carries it out, and tag those commits with a `Decision: Dn` trailer.
- Never squash, rebase or force-push shared history: it breaks the worklog's links to commits.
