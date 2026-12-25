#!/usr/bin/env bash
# Everything CI runs.
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --locked
uv run ruff check .
uv run mypy
uv run pytest -q
