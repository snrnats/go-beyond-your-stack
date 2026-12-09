.PHONY: dev infra migrate lint format test audit hooks hooks-install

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
	uv run ty check src/ tests/

format:
	uv run ruff format
	uv run ruff check --fix

test:
	uv run pytest -n auto

audit:
	uv run pip-audit

hooks:
	uv run prek run --all-files
