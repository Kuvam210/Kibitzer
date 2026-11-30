.PHONY: setup run worker test lint typecheck audit check

setup:
	uv python install 3.12
	uv sync --locked --all-groups
	uv run pre-commit install

run:
	uv run uvicorn chess_tracker.app:app --reload --app-dir src

worker:
	uv run python -m chess_tracker.worker

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

audit:
	uv run pip-audit --skip-editable

check: lint typecheck test audit
