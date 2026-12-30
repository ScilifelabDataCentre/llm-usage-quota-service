# LLM Usage and Quota Service

![Status: Work in Progress](https://img.shields.io/badge/status-work%20in%20progress-yellow)
[![Lychee Link Checker](https://github.com/ScilifelabDataCentre/data-centre-template/actions/workflows/lychee-main.yml/badge.svg?branch=main)](https://github.com/ScilifelabDataCentre/data-centre-template/actions/workflows/lychee-main.yml)

An API-first service for token budgets and usage tracking, built to work with Open WebUI.
A filter installed in Open WebUI calls the service before each request (check limits) and after it
(record token usage). Design: [docs/architecture.md](docs/architecture.md).

## Branch Strategy

This repository uses trunk-based development, meaning we skip a development branch.
Work should be performed in short-lived feature branches, then merged into the main branch after PR review.

## Setup for local development

```bash
# Clone the git repository:
git clone https://github.com/ScilifelabDataCentre/llm-usage-quota-service.git
cd ./llm-usage-quota-service

# Install Python 3.14 (if needed), all dependencies and dev tools into .venv:
uv sync

# Install the git hooks (ruff lint + format on commit):
uv run pre-commit install
```

### Run locally

```bash
# Directly, with auto-reload:
uv run uvicorn --factory quota_service.main:create_app --reload

# Or in Docker, together with PostgreSQL:
docker compose -f deploy/compose.dev.yml up --build

curl http://127.0.0.1:8000/healthz   # {"status":"ok"}
```

The service must run with **one** uvicorn worker: usage counters are kept in memory.

## Development

### Versioning

This project uses semantic versioning: "major.minor.patch"

When starting new work, bump the appropriate version in:
- ./pyproject.toml, version = "major.minor.patch"

### Git workflow

Create feature branch from main:
```bash
git checkout main
git fetch origin
git pull

git checkout -b AIS-<nr>-<branch-task>

# ... do work ...

# run quality gate checks:
chmod +x ./scripts/check.sh
./scripts/check.sh

# or run each check individually:
uv run ruff check .
uv run ruff format .     # rewrites files in place
uv run ruff format --check .
uv run mypy src

# run unit tests
uv run pytest -m "not integration and not system"

git add .
git commit -S -m "<commit-message>"
git push -u origin <branch name>

# Create PR
```

### Managing the virtual environment and maintaining dependencies

The python virtual environment is managed with uv together with a pyproject.toml file.

```bash
# Packages are added and removed using uv:
uv add <pkg>
uv remove <pkg>

# Add a dev tool into the [dependency-groups]:
uv add --dev <pkg>
```

uv add updates pyproject.toml, updates uv.lock, and installs the package into .venv.
uv add fills in a sensible lower bound. Commit both files whenever they change.
uv.lock records the exact versions installed.

Optionals, --optional, are to be reserved for optional backends that the user can install.

## Testing

```bash
uv run pytest -m "not integration and not system"   # unit tests: fast, no Docker or network
uv run pytest -m integration                        # needs Docker (testcontainers PostgreSQL)

# Unit tests with coverage (CI requires >= 90 % on src/quota_service/domain/):
uv run coverage run -m pytest -m "not integration and not system"
uv run coverage report
```

Load tests use Locust and are run manually: `uv sync --group load`.

CI runs in GitHub Actions: `ci-dev.yml` (lint, type-check, unit tests) and
`ci-test.yml` (integration tests, image build and `/healthz` smoke test).

## Usage
