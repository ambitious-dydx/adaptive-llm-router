.PHONY: install test lint run benchmark

install:
	python3 -m venv .venv
	.venv/bin/pip install -e ".[dev]"

test:
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check .

run:
	.venv/bin/uvicorn adaptive_router.api:app --reload --port 8000

benchmark:
	.venv/bin/python benchmarks/evaluate.py
