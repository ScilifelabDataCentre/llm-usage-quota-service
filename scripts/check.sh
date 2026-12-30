#!/usr/bin/env bash
# Quality gate: lint, format, type-check (same checks as the lint job in ci-dev.yml).
#   scripts/check.sh         verify only, never modify files (local + CI)
#   scripts/check.sh --fix   apply lint fixes and formatting, then type-check
#
# Ruff covers the whole repo, including integrations/ (linted as Python 3.12
# via integrations/ruff.toml). mypy covers the service package in src/.
set -euo pipefail
cd "$(dirname "$0")/.."   # run from repo root regardless of cwd

if [[ "${1:-}" == "--fix" ]]; then
  uv run ruff check --fix .   # lint fixes first...
  uv run ruff format .        # ...then format (Ruff's recommended order)
else
  uv run ruff check .
  uv run ruff format --check .
fi

uv run mypy src
