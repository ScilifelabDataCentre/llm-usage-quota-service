# AGENTS.md

Guidance for AI coding agents working in this repository. Read this file first, then `docs/architecture.md`.

## Project

**LLM Usage and Quota Service**: token budgets and usage tracking for Open WebUI.
An API-first service that an Open WebUI filter calls before each request (check limits) and after it (record token usage). Open source, MIT license.

- **Repo:** `llm-usage-quota-service`
- **Source of truth for design:** `docs/architecture.md`. If a task conflicts with it, stop and ask; don't silently change the design.
- **Decisions already made:** recorded in `docs/architecture.md` (marked *Decided*).

## Current status

- M0 (Open WebUI verification) is done. Its findings are in `docs/architecture.md` §2.
- **Now: M1, repo skeleton and CI.** Nothing beyond the skeleton exists yet.

### M1 tasks

1. `pyproject.toml` managed with `uv` (`uv.lock` committed): package `quota_service` in `src/`, Python `>=3.14`, the dependencies and dev tools listed under *Stack*.
2. Tool config in `pyproject.toml`: ruff (lint + format), mypy (strict for `src/quota_service/domain/`), pytest (+ markers below), coverage.
3. Directory layout from `docs/architecture.md` §6, with empty packages and `__init__.py` files.
4. A minimal FastAPI app factory (`main.py`) with `GET /healthz`, and one unit test for it.
5. `Dockerfile` (multi-stage, non-root user, runs uvicorn with **one** worker) and `deploy/compose.dev.yml` (service + PostgreSQL).
6. GitHub Actions: `ci-dev.yml` and `ci-test.yml`
7. Pre-commit config (ruff).
8. Update the existing `README.md` if needed (short: what it is, how to run locally, how to test).

Done means: `uv sync`, all commands under *Commands* pass locally and in CI, and `docker compose -f deploy/compose.dev.yml up` starts the service and answers `/healthz`.

## Stack

- **Service:** Python 3.14, FastAPI, Pydantic v2 + pydantic-settings, SQLAlchemy 2 (async) + asyncpg, Alembic, structlog, prometheus-client, PyYAML.
- **Dev:** uv, ruff, mypy, pytest, pytest-asyncio, httpx, respx, testcontainers, hypothesis, pre-commit. Locust for load tests (manual, not in CI).
- **Open WebUI filter** (`integrations/openwebui/quota_filter.py`): runs *inside* Open WebUI, so it must work on **Python 3.12** and use only what Open WebUI ships (`httpx`, `pydantic`). Configure ruff with `target-version = "py312"` for `integrations/`. It is not part of the `quota_service` package.

## Commands

```bash
uv sync                                  # install
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run pytest -m "not integration and not system"   # unit tests (fast, no Docker)
uv run pytest -m integration             # needs Docker (testcontainers PostgreSQL)
uv run pytest -m system                  # full stack via deploy/compose.system.yml (later, M4)
```

Pytest markers: `integration`, `system`. Unmarked tests are unit tests and must not use the network, Docker or a real database.

## Code rules and conventions

- Python, packaged via `pyproject.toml`. Check it for the actual layout, entry
  point and dependencies before adding new ones.
- Keep dependencies few.
- Use typed functions and small modules. Errors shown to users should be
  actionable messages with non-zero exit codes, not tracebacks.
- **`domain/` is pure:** no I/O, no FastAPI, no database, no `datetime.now()`. Time comes from the injectable clock (`clock.py`). This is where limits, windows and tier resolution live, and it needs ≥ 90 % test coverage.
- **Layers:** `api/` (HTTP) → `domain/` (rules) ↔ `store/` (counters, persistence) via protocols. `api/` must not import `db/` directly.
- **Configuration:** environment variables via pydantic-settings (`settings.py`); quota rules only in the YAML policy file. No hard-coded limits, group names or tier names in code.
- **One process:** counters are in memory, so the service runs as one replica with one uvicorn worker. Don't add multiprocessing or worker settings.
- Type hints everywhere; small functions; docstrings on public functions. Follow ruff's defaults otherwise.
- Database changes only through Alembic migrations.
- Run tests before considering a task done.
- If asked to write a commit message, write a short message, if applicable use a prefix of "feat" for features, "fix" for fixes. Do not mention work on tests unless that was the primary work done.

## Don'ts
- Don't stray from the core task given. Any refactoring or other changes should first be explicitly asked.
- Don't make any commits or other git work other than git reads.

## Tests

- Write tests with `pytest`.
- Write or update tests in the same change as the code. Test-first for limit and window rules.
- Unit-test edge cases explicitly: month ends, leap years, DST changes in `Europe/Stockholm`, limits exactly at the boundary.
- Concurrency tests for the counter store (see `docs/architecture.md` §7).

## Security and privacy

- **Never store or log prompt or response content.** Only counts, ids, model names and timestamps.
- No secrets in code, tests, examples or CI files. API keys come from environment variables or secrets.
- Example policy files use placeholder numbers and generic group names, not SciLifeLab's real configuration.
- Don't use "Open WebUI" or "OI" in package, image or project names (trademarks); saying the service works *with* Open WebUI is fine.

## Working style

- Small, focused changes with a clear commit message (Conventional Commits, e.g. `feat:`, `fix:`, `ci:`, `docs:`).
- Don't add dependencies beyond *Stack* without saying why.
- When something in `docs/architecture.md` is unclear or seems wrong, ask instead of guessing. When a change makes part of it outdated, update it in the same change.
- Keep this file up to date when commands, layout or the current milestone change.

## Known issues
Make a note whether each issue should be addressed soon or delayed.
-

## Out of scope
See docs/architecture.md
