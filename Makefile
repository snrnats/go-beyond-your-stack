.PHONY: dev infra migrate lint format test eval audit hooks hooks-install

dev:
	uv sync --all-groups
	uv run prek install

infra:
	docker compose up -d --wait

migrate:
	uv run alembic upgrade head

lint:
	uv run ruff format --check
	uv run ruff check
	uv run ty check src/ tests/ evals/

format:
	uv run ruff format
	uv run ruff check --fix

test:
	uv run pytest -n auto

# Scores the grader on the labelled answers with the real LLM (needs ANTHROPIC_API_KEY).
eval:
	uv run python -m evals run grader --label local --reps 2

audit:
	uv run pip-audit

hooks:
	uv run prek run --all-files
