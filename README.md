# LLM Usage and Quota Service

![Status: Work in Progress](https://img.shields.io/badge/status-work%20in%20progress-yellow)
[![Lychee Link Checker](https://github.com/ScilifelabDataCentre/data-centre-template/actions/workflows/lychee-main.yml/badge.svg?branch=main)](https://github.com/ScilifelabDataCentre/data-centre-template/actions/workflows/lychee-main.yml)

This is a service for token budgets and usage tracking for Open WebUI.

## Branch Strategy

This repository uses trunk-based development, meaning we skip a development branch.
Work should be performed in short-lived feature branches, then merged into the main branch after PR review.

## Setup for local development

```bash
# Clone the git repository:
git clone git clone https://github.com/ScilifelabDataCentre/llm-usage-quota-service.git
cd ./llm-usage-quota-service
```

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
# format
ruff format .    # rewrites files in place
# lint
ruff check .
uv run ruff format --check src tests
# mypy checks
uv run mypy

# run tests
pytest tests/unit -v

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

## Usage
