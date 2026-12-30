# Architecture and MVP Implementation Plan

Status: Draft (2026-12-29)

---

## 1. Goals and scope of the MVP

**In scope (v0.1):**
- Per-user limits on **requests**, **input tokens**, **output tokens** (and optionally total tokens), over **minute / hour / day / month** windows, optionally **per model**.
- **Tiers** (budget levels) resolved from the user's Open WebUI groups (assigned in Open WebUI for now; Keycloak sync maybe a future step), with a deterministic precedence rule and per-user overrides. The number of tiers and group→tier mappings is fully configurable in the policy file (§4.2): adding, removing or renaming tiers/groups needs no code change, only a policy reload. The four SciLifeLab levels are just our configuration.
- A global technical rate limit (today's 60 req/min) expressed as a normal limit, so the current stop-gap filter can be retired.
- **Usage tracking** for UI and API traffic, persisted in PostgreSQL for long-term reporting.
- An Open WebUI filter (thin client) that calls the service in `inlet` (check) and `outlet` (record usage).
- A read endpoint for "my current quota", and a status message to the user in the chat when they are close to / over a limit.
- **Shadow mode**: evaluate and log decisions without blocking, so budget numbers can be tuned on real traffic before enforcing.
- Prometheus metrics + structured JSON logs (fits the existing Loki/Grafana stack).

**Out of scope for MVP (designed for, not built):** admin UI, DB-backed config editing, multi-replica HA (Redis counter store), cost/currency budgets, group/shared budgets (pooled quota per group), capping `max_tokens` to the remaining budget.

**Not planned at any stage:** pre-request token estimation or tokenisation for blocking (see §3.2, decided 2026-12-14).

---

## 2. Findings that shape the design

From the Open WebUI plugin docs, **checked against OWUI v0.13.3 in M0** (2026-12-16 and 2026-12-29; results in external documentation). Items 2, 3 and 8 are updated with the M0 results; UI-side behaviour not yet.

1. **Filters run on API calls too.** `inlet()` and `stream()` always run for `/api/chat/completions`; `outlet()` also runs for API calls, gated by `ENABLE_API_OUTLET_FILTERS` (default on). → One filter covers both UI and API usage. Keep that env var on.
2. **Filter bypass routes (M0 T10).** Filtered, with outlet and correct usage: `/api/chat/completions`, `/api/v1/chat/completions` and `/api/v1/messages` (the docs say otherwise for the last one). **Bypass:** `/openai/chat/completions` and `/openai/responses` answer a normal user's API key without running the filter. `/ollama/*` fails today only because no Ollama backend is configured. → Block `/openai/*` model routes and `/ollama/*` at the ingress/reverse proxy. **This is a security requirement, not a nice-to-have.**
3. **Usage in outlet (M0 T1, T2, T2b).** Usage is in `outlet` at the last assistant message (`messages[-1].usage`) and equals vLLM's count, including reasoning tokens, which are part of the output tokens. For streaming requests usage only exists if `stream_options.include_usage=true`, and OWUI v0.13.3 does not set it. → The filter **sets `include_usage=true` on every streaming request in inlet**; tested to give correct usage whatever the client sent. Side effect: clients also receive the final usage chunk.
4. **Inlet → outlet correlation.** `__metadata__` is a live dict shared by inlet and outlet in the same request, so the filter can stash a `request_id` in inlet and read it in outlet.
5. **Groups are not in `__user__`.** The user dict has no groups field. But filters run in-process with access to the `open_webui` package, so the filter can look up the user's groups via OWUI's `Groups` model (cheap DB call; cache ~60 s in the filter). For now, groups are assigned by hand in Open WebUI's admin panel, so a change applies as soon as the filter's cache expires. *Later, with Keycloak:* OWUI group membership is synced from the `groups` claim at each login, so tier changes would take effect at the user's next login, and admin users' groups are not synced.
6. **Background tasks.** `__metadata__` contains `task` (title generation, tags, follow-ups…). These consume GPU tokens too. → Record them as usage with `source=task`; exempt them from request-rate limits by default (configurable).
7. **Blocking.** Raising an exception in `inlet` aborts the turn; the message is shown to the user. The filter turns a deny decision into a clear, friendly error ("Monthly output-token budget reached; resets on 1 Jan 00:00").
8. **Client disconnects (M0 T6b).** When an API client disconnects mid-stream, `outlet` never runs and no usage is reported. The UI stop button is probably the same (not verified). → Handled by the service, see §3.3.

---

## 3. Architecture overview

```mermaid
flowchart LR
  U[User: browser / API key] --> OWUI
  subgraph OWUI[Open WebUI]
    F[Quota filter<br/>inlet / outlet]
  end
  F -- POST /v1/check --> QS
  F -- POST /v1/usage --> QS
  OWUI --> VLLM[vLLM backends]
  subgraph QS[Quota Service]
    API[FastAPI API] --> ENG[Limit engine<br/>pure domain logic]
    ENG --> CS[(Counter store<br/>in-memory)]
    API --> WB[Write-behind flusher]
    WB --> PG[(PostgreSQL)]
    PG -. rehydrate on start .-> CS
  end
  QS -- /metrics --> PROM[Prometheus/Grafana]
  QS -- JSON logs --> LOKI[Loki]
```

**Shape: a small core with adapters.** The service is a generic "check / record" API. The OWUI filter is one adapter. Because the core knows nothing about OWUI, a different adapter (e.g. an OpenAI-compatible proxy in front of vLLM using OWUI's forwarded user headers, or another frontend) can be added later without touching the core. This keeps the project generic for open-source use.

### 3.1 Request flow

1. **inlet** – filter builds `{request_id, user_id, groups, model, source (ui|api|task), client metadata}` and calls `POST /v1/check` (timeout ~250 ms).
2. Service resolves the user's **tier** → applicable **limits**; compares current counters for each (metric, window, model scope). Requests are counted **at check time** (so rate limits work); tokens are counted **at record time**.
3. Response: `allow | deny`, the limiting rule, `retry_after`, and a compact remaining-quota summary. In shadow mode `allow` is always returned with `would_deny=true`.
4. Filter: deny → raise with a user-facing message; allow → optionally emit a status warning when > 80 % of any budget is used.
5. **outlet** – filter extracts `usage` (input/output tokens) from the final assistant message and calls `POST /v1/usage` fire-and-forget (background task, small retry).
6. Service updates in-memory counters and enqueues the event for the write-behind flusher.

### 3.2 Token accounting before the request (open question in the initial plan)

**[Decided 2026-12-14] Accept imprecision; reconcile in outlet.** The check denies only if the user is *already* at/over a limit. A user can therefore overshoot by at most one request. Rationale: a tokenizer in the filter is model-specific, heavy, and still can't know output length. This is the long-term approach, not an MVP shortcut: no pre-request token estimation or estimate-based blocking is planned, now or later.

### 3.3 Requests that never report usage

**[Decided 2026-12-29]** Some checked requests never report token usage, mainly streams cut off by the client (§2.8). Two mechanisms work together:

1. **Request limits.** Requests are counted at check time, so unreported requests count against request limits like any other. A monthly request limit per tier caps how often anyone can cut off streams to avoid token accounting. (Already supported: `requests` is a normal metric.)
2. **Fixed token charge after a timeout.** The service keeps each checked request as *pending*. If no usage arrives within `unreported_request.timeout` (default 15 min; must be longer than the longest possible generation), it records a fixed charge of `input_tokens` / `output_tokens` from the policy, with `estimated=true` and `status=orphaned`. The same applies when `outlet` runs but the usage is missing (`status=missing_usage`).
   - Configurable globally, with an optional per-tier override. `0` means no token charge (request limits still apply).
   - If real usage arrives after the charge was recorded, the real numbers replace the charge (idempotent per `request_id`).
   - Metric `orphaned_requests_total` (by tier, model, source) shows how often it happens; if it stays near zero, the exact charge barely matters.
   - This is accounting after the fact, not blocking, so it does not conflict with §3.2.

---

## 4. Quota Service internals

### 4.1 Domain model

- **Metric**: `requests | input_tokens | output_tokens | total_tokens`
- **Window**: `minute | hour | day | month` — **fixed calendar windows** in a configured timezone (default `Europe/Stockholm`), so "resets at midnight / on the 1st" is easy to explain. DST and month-length edge cases are covered by unit tests. (Sliding windows can be added later for the minute limit.)
- **Limit**: `(metric, window, value, model_scope)` where model_scope is `*` or a model glob/list.
- **Tier**: name, `priority`, list of limits, optional `exempt_sources` (e.g. `task`), optional `unreported_request` charge override (§3.3).
- **Policy**: timezone, tiers, group→tier mappings, default tier, per-user overrides, global limits (applied to everyone on top of tier limits), `unreported_request` defaults (§3.3), `mode: enforce | shadow`.

**[Decided 2026-12-14] Precedence:** if a user maps to several tiers, the tier with the **highest explicit `priority`** wins. Per-user overrides beat group mappings. Unknown users / no matching group → `default_tier`. Deterministic and easy to audit (alternative "most generous limit per metric" is harder to reason about).

### 4.2 Policy configuration

**[Decided 2026-12-14] MVP: a YAML policy file** (GitOps-friendly, reviewable in PRs, easy for other open-source users), validated with Pydantic at startup, hot-reloadable via `POST /v1/admin/reload` or SIGHUP. DB-backed policy + admin API is post-MVP.

```yaml
mode: shadow            # shadow | enforce
timezone: Europe/Stockholm
default_tier: unaffiliated
global_limits:
  - { metric: requests, window: minute, value: 60 }
unreported_request:      # §3.3: charge for checked requests that never report usage
  timeout: 15m
  input_tokens: 2_000
  output_tokens: 10_000  # 0 = no token charge
tiers:
  infra_staff:
    priority: 100
    limits:
      # Any metric can be combined with any window; list as many limits as needed.
      - { metric: input_tokens,  window: month, value: 100_000_000 }
      - { metric: output_tokens, window: month, value: 20_000_000 }
      - { metric: output_tokens, window: day,   value: 2_000_000 }
  research:
    priority: 50
    limits:
      - { metric: requests,      window: month, value: 20_000 }
      - { metric: output_tokens, window: month, value: 5_000_000 }
      - { metric: output_tokens, window: day,   value: 500_000, models: ["*-70b*"] }
  partnership:
    priority: 90
    limits: [ ... ]
  unaffiliated:
    priority: 10
    limits: [ ... ]
group_mappings:          # OWUI group name -> tier
  "Core staff": infra_staff
  "Affiliated": research
  "Partnership": partnership
  "Unaffiliated": unaffiliated
user_overrides: {}       # owui_user_id -> tier
task_requests_exempt: true
```
(Numbers are placeholders.)

### 4.3 Counter store and persistence

- **`CounterStore` protocol** with an `InMemoryCounterStore` for the MVP. Keys: `(user_id, metric, window, window_start, model)`; per-model counters are summed for `*`-scoped limits. Expired windows are pruned periodically.
- **PostgreSQL is the source of truth; memory is a cache.** Every usage record is appended to `usage_events`. A **write-behind flusher** batches inserts every N seconds (**default 30 s**, set 2026-12-14, configurable; the initial plan's 5 min also works but widens the crash-loss window for no real gain at this scale) and flushes on graceful shutdown.
- **Rehydration on startup:** sum `usage_events` for the current month (and current day/hour/minute) per user/model and load into memory. At ~150 users this is a cheap query; add hourly aggregations later if it grows.
- **Idempotency:** `request_id` is unique; duplicate `/v1/usage` calls are ignored.
- **Single replica, single worker** for MVP (one uvicorn worker — multiple workers would each hold separate counters). Documented as a hard constraint. HA path: a `RedisCounterStore` behind the same protocol, then N stateless replicas.

**Tables (Alembic-managed):**
- `usage_events(id, request_id UNIQUE, user_id, model, source, tier, groups[], input_tokens, output_tokens, estimated bool, status [ok|orphaned|missing_usage|error], created_at)` — indexed on `(user_id, created_at)` and `(created_at)`; partition by month later.
- `pending_requests` is in-memory only (checked-but-not-reported), closed by timeout with the fixed charge (§3.3). On restart, pending requests are lost (≤ 15 min of unreported requests go uncharged; acceptable for MVP).
- `decisions_log` *(optional, shadow mode)* — sampled deny/would-deny decisions for tuning; logs may suffice.

**Privacy [Decided 2026-12-14]:** never store prompt/response content. Store OWUI user id; email/name optional via config. Configurable retention for raw events.

### 4.4 API (v1, OpenAPI generated by FastAPI)

| Method & path | Caller | Purpose |
|---|---|---|
| `POST /v1/check` | filter | Evaluate limits, count the request, return decision + remaining |
| `POST /v1/usage` | filter | Record token usage for a `request_id` (idempotent) |
| `GET /v1/users/{user_id}/quota` | filter / UI / user tooling | Current usage vs limits per window |
| `GET /v1/usage` | admin / reporting | Aggregates with filters (`user`, `tier`, `model`, `source`, `from`, `to`, `group_by`) |
| `GET /v1/policy` | admin | Effective policy (validated) |
| `POST /v1/admin/reload` | admin | Reload policy file |
| `GET /healthz`, `/readyz` | infra | Liveness / readiness (ready after rehydration) |
| `GET /metrics` | Prometheus | Decisions, latency, usage counters, flush lag, orphans |

**Auth [Decided 2026-12-14]:** static bearer API keys from env/secret, two scopes: `client` (check/usage/quota) and `admin`. Service is internal-network only.

### 4.5 Performance targets

`/v1/check` is a dict lookup plus arithmetic: target **p99 < 20 ms in-service**, < 50 ms including the network hop. The filter keeps one long-lived async HTTP client (connection reuse), uses a short timeout, and does the outlet call in a background task so the user never waits on it.

**Failure policy [Decided 2026-12-14]:** filter valve `fail_mode: open | closed`, default **open** (an outage of the quota service must not take down chat), with a loud metric/log when it happens.

---

## 5. Open WebUI filter (adapter)

- Single file, `integrations/openwebui/quota_filter.py`, installable via the OWUI Functions UI/API. Minimal dependencies (use an HTTP client already shipped with OWUI; confirm in M0).
- **Valves:** `service_url`, `api_key`, `timeout_ms`, `fail_mode`, `warn_threshold`, `include_user_email` (bool, default off: also send the user's email with each check so it can be stored next to the user id, see Privacy in §4.3), `debug`. There is no `mode` valve on purpose: shadow/enforce is set centrally in the policy file, so the service is the single source of truth and logs every would-deny decision.
- **inlet:** generate/stash `request_id` in `__metadata__`; resolve groups (cached); set `stream_options.include_usage=true` on streaming requests (§2.3); call `/v1/check`; raise on deny; optional status emit (only possible from inlet: outlet gets no `__event_emitter__`).
- **outlet:** read usage from the last assistant message (`messages[-1].usage`); if missing, report the request without usage so the service applies the fixed charge (§3.3); schedule `/v1/usage`.
- Runs inside Open WebUI: **Python 3.12** (OWUI v0.13.3); use `httpx` (0.28 ships with OWUI). Keeps no state of its own; don't rely on `__global_state__` (not injected in v0.13.3).
- Logic split into **pure functions** (payload building, usage extraction, message formatting) that are unit-testable without OWUI installed; the `Filter` class is a thin wrapper.
- Replaces the existing 60 rpm filter and the log-based usage output (keep the log line during transition for Loki dashboards).

---

## 6. Repository setup (`llm-usage-quota-service`)

```
llm-usage-quota-service/
├── src/quota_service/
│   ├── main.py                # app factory, lifespan (rehydrate, flusher)
│   ├── settings.py            # pydantic-settings (env)
│   ├── api/                   # routers: check, usage, quota, admin, health
│   ├── domain/                # PURE: models, windows, limits engine, tier resolution
│   ├── policy/                # YAML loader + validation
│   ├── store/                 # CounterStore protocol, in-memory impl, flusher, repository
│   ├── db/                    # SQLAlchemy models, alembic/
│   ├── clock.py               # injectable clock (tests control time)
│   └── observability.py       # logging, metrics
├── integrations/openwebui/quota_filter.py
├── tests/
│   ├── unit/                  # domain, policy, store, filter pure functions
│   ├── integration/           # API + real Postgres (testcontainers)
│   ├── system/                # docker compose: OWUI + service + PG + mock LLM (API-level, no browser)
│   └── load/                  # locust scenarios (run manually / on demand, not in CI)
├── deploy/
│   ├── compose.dev.yml        # service + Postgres
│   └── compose.system.yml     # + Open WebUI + mock OpenAI backend
├── examples/policy.example.yaml
├── docs/                      # design docs such as architecture.md, api.md (later)
├── Dockerfile                 # multi-stage, non-root
├── pyproject.toml / uv.lock
├── .github/workflows/         # ci-dev.yml, ci-test.yml (release.yml later)
├── LICENSE, README.md, CONTRIBUTING.md, SECURITY.md
└── AGENTS.md
```

**Stack [Proposed]:** Python 3.14 (service; the OWUI filter must run on Open WebUI's Python, 3.12 in v0.13.3), FastAPI, Pydantic v2 + pydantic-settings, SQLAlchemy 2 (async) + asyncpg, Alembic, structlog, prometheus-client; `uv` for env/deps; ruff (lint+format), mypy (strict on `domain/`); pytest, pytest-asyncio, httpx/respx, testcontainers, hypothesis, locust. Python matches the OWUI filter ecosystem and lets the team read both sides.

**CI-dev:** lint + type-check → unit. On feature branches.

**CI-test:** integration (PostgreSQL via testcontainers) → build + `/healthz` smoke test → system tests (from M4). All branches.

**Open-source hygiene:** **MIT license** (decided 2026-12-14, following SciLifeLab Data Centre's policy for its open-source projects), no OWUI trademarks in names, example policy without internal numbers.

---

## 7. Test strategy

| Layer | What | Tooling |
|---|---|---|
| **Unit – domain** | Window boundaries (month ends, leap years, DST switch in Europe/Stockholm), limit evaluation per metric/window/model scope, global + tier limits combined, precedence & overrides, shadow mode, task exemption | pytest, injected clock, hypothesis for counter invariants |
| **Unit – policy** | Valid/invalid YAML, unknown tiers in mappings, duplicate priorities, reload keeps old policy on error | pytest |
| **Unit – store** | Increment/prune, idempotent usage, orphan timeout applies the fixed charge (global and per-tier override, `0` = none), late real usage replaces the charge, missing-usage reports, flusher batching & retry with a fake repository | pytest-asyncio |
| **Concurrency** | Many concurrent `check` calls for one user at the limit → exactly the allowed number pass (no overshoot on request limits); concurrent duplicate `request_id`s → counted once; `usage` arriving while the flusher swaps its buffer → no lost or double-written events; policy reload during traffic → each decision uses one consistent policy; requests during startup rehydration → rejected by `/readyz` gating, not evaluated on empty counters | pytest-asyncio (`asyncio.gather` with many tasks, injected delays at await points) |
| **Unit – filter** | Payload building, `include_usage` forced on streaming requests (client sent true / false / nothing), usage extraction (stream / non-stream / missing usage / task requests), deny message text, fail-open/closed on timeout and 5xx | pytest, respx |
| **Integration** | API contract via httpx `AsyncClient`; check→usage→flush→DB; **restart → rehydrate → same decisions**; concurrent API calls for the same user produce the same totals in memory and in Postgres; migrations upgrade/downgrade; auth scopes | testcontainers Postgres |
| **System** | Real Open WebUI + filter installed via API + mock OpenAI-compatible backend that returns known usage: UI-style and API-key calls are both counted; user is blocked at limit; groups → tier; a client that disconnects mid-stream gets the fixed charge after the timeout; `/openai/*` and `/ollama/*` blocked at proxy | docker compose, pytest |
| **Load** | `/v1/check` + `/v1/usage` at e.g. 10× current peak; p99 latency, no lost events across a flush | locust (scenarios kept in `tests/load/`, versioned with the API) |
| **E2E (UI, post-MVP)** | Cypress tests of what users see in the Open WebUI chat: deny message, 80 % warning | Cypress, against the system-test stack |

Coverage gate on `domain/` (e.g. ≥ 90 %); no gate on glue code.

---

## 8. Milestones

Recorded in external documentation.

---

## 9. Open questions

1. Ingress blocks `/openai/*` model routes (`/openai/chat/completions`, `/openai/responses`) and `/ollama/*` for quota-governed users (updated after M0 T10; `/api/v1/messages` is filtered and stays open).
2. What users see: in-chat warnings at 80 % + quota endpoint.

## 10. Risks

- **Bypass routes** (§2.2) — mitigated at ingress; covered by a system test.
- **Missing usage data** (cut-off streams, other backends) — fixed charge after a timeout, flagged `estimated`, plus request limits (§3.3); metric `orphaned_requests_total`.
- **Extra usage chunk** sent to clients that didn't ask for it (§2.3) — standard OpenAI behaviour; if a client breaks, drop the chunk in `stream()` for those clients.
- **OWUI plugin API drift** across versions — pin a tested OWUI version range in the filter header (`required_open_webui_version`) and in the system tests.
- **Group sync only at login** (once Keycloak is added) — tier changes are delayed; document it; per-user overrides give an immediate lever.
- **Crash between flushes** loses ≤ flush interval of usage — acceptable for MVP; Redis/WAL later if needed.
