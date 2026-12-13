# QueueMind AI

QueueMind AI is an AI-assisted customer support operations platform that prioritizes inbound complaints by **actual customer safety, legal exposure, and suspected fraud risk** rather than emotional tone, arrival order, or social-media follower counts.

**Core separation of responsibilities:** AI agents assist with queue investigation, cross-channel message synthesis, and operator workflows via **Vercel Eve**, while the **Python FastAPI backend** owns all deterministic risk classification, priority calculations, role-based access control (RBAC), tenant isolation, human-in-the-loop (HITL) enforcement, and audit persistence.

---

## Capabilities

- **Complaint Intake & Case Consolidation:** Preserves immutable inbound messages (`email`, `website_chat`, `instagram`, `x`), distinguishes verified vs. unverified social identities, and links chronological follow-ups under consolidated cases.
- **Deterministic Risk & Priority Engine (`P0`–`P4`):** Applies hard safety overrides (`P0_CRITICAL` for sparking, fire, smoke, burning smell, electric shock, or physical danger) and legal/fraud overrides (`P1_HIGH`), plus configurable weighted scoring for `P2_ELEVATED`–`P4_LOW`.
- **AI Investigation Copilot (Vercel Eve):** Coordinates the root Operations Agent and specialist subagents (`safety_risk_specialist`, `case_investigation_specialist`) through 7 typed Zod-validated FastAPI tools.
- **Human-in-the-Loop Governance:** Consequential actions (`REFUND_EXECUTION`, `ORDER_CANCELLATION`, `PUBLIC_SOCIAL_REPLY`) pause at Eve's HITL confirmation gate to create a `PENDING` backend approval, require a separate authorized reviewer (`support_manager`, `ops_lead`, or `admin`), enforce anti-self-approval, and execute idempotent non-executing mock adapters.
- **Operator Dashboard & Same-Origin BFF:** Next.js App Router console (`/`, `/cases/[caseRef]`, `/assistant`, `/audit`, `/admin`) using `HttpOnly` session cookies, double-submit CSRF tokens, and strict upstream proxy allowlists.
- **Multi-Tenant Isolation & RBAC:** Tenant-scoped database queries, `404` IDOR protection with audit events, and four server-enforced roles (`support_agent`, `support_manager`, `ops_lead`, `admin`).
- **Tamper-Evident Audit Ledger:** Per-tenant monotonic sequence numbers and SHA-256 hash chaining (`GET /audit/verify`, `python -m scripts.verify_audit`). *(ORM hooks block application edits/deletes and verification detects tampering; database-level role privileges must still prevent privileged direct SQL modifications in production.)*
- **Evaluation & Regression Harness:** Pure-Python intelligence benchmarks, isolated offline mock evaluations, live OpenRouter evaluations, and multi-service PostgreSQL end-to-end integration tests.

---

## Architecture

```mermaid
flowchart LR
    Browser["Operator Browser"] -->|"Same-origin HTTP/HTTPS + qm_session HttpOnly cookie + X-CSRF-Token"| WebUI["Next.js Dashboard & BFF (web/, :3000)"]
    WebUI -->|"/api/backend/* (Bearer JWT + X-Correlation-ID)"| FastAPI["FastAPI Backend (queuemind/, :8000)"]
    WebUI -->|"/api/eve/* (Bearer JWT + unbuffered NDJSON stream)"| Eve["Vercel Eve Channel & Agent (agent/, :4274)"]
    Eve -->|"Typed tools + verified caller JWT from token vault"| FastAPI
    FastAPI -->|"SQLAlchemy 2.x (intelligence, RBAC, approvals, audit_logs)"| DB[("PostgreSQL 16 / SQLite")]
    Eve -->|"AI SDK 7 / OpenRouter or MockModel"| LLM["LLM Provider"]
```

- **Next.js Dashboard & BFF (`web/`, port `3000`):** Renders operator views, holds FastAPI JWTs server-side in `HttpOnly` cookies, enforces `Origin` + `X-CSRF-Token`, and proxies allowlisted REST and Eve streaming endpoints.
- **Vercel Eve Runtime (`agent/`, port `4274`):** Validates HS256 JWTs on `/eve/v1/*`, isolates caller JWTs inside an in-memory server-side vault, propagates operator identity to specialist subagents, and enforces `approval: always()` HITL prompts on `request_action_approval`.
- **FastAPI Backend (`queuemind/`, port `8000`):** Runs deterministic classification, risk detection, priority overrides, RBAC, multi-tenant scoping, atomic approval state transitions, mock external adapters, and SHA-256 hash-chained auditing.

Detailed architecture docs: [Overview](docs/architecture/overview.md) | [Backend](docs/architecture/backend.md) | [Agent Runtime](docs/architecture/agent-runtime.md) | [Dashboard](docs/architecture/dashboard.md) | [Data Model](docs/architecture/data-model.md) | [Request Lifecycle](docs/architecture/request-lifecycle.md) | [Multi-Channel Intake](docs/reference/multichannel-intake.md)

---

## Technology Stack

| Layer | Technology & Repository Version |
| --- | --- |
| Backend Runtime | Python `>=3.12` (verified on `3.14.7`; CI targets `3.12`) |
| Web API & Validation | FastAPI `0.167.0`, Pydantic `2.14.4`, `pydantic-settings` `2.16.4`, Uvicorn `0.56.0` |
| Persistence & Migrations | SQLAlchemy `2.1.10`, Alembic `1.20.1`, `psycopg` `3.3.10`, PostgreSQL `16` (`16-alpine` in Compose) |
| Agent Runtime & LLM SDK | Vercel Eve `1.11.0`, AI SDK `7.1.4`, `@openrouter/ai-sdk-provider` `3.1.0`, Zod `4.6.7` |
| Dashboard Frontend | Next.js `16.5.1`, React `19.3.1`, TypeScript `5.8.3`, Tailwind CSS `4.1.11` |
| Testing & Linting | Pytest `9.2.0`, Ruff `0.17.7`, Node built-in test runner, Vitest `4.1.12`, jsdom `26.1.0` |

---

## Prerequisites

- **Required for local development:**
  - Python `3.12+` (`python3`, `venv`)
  - Node.js `24.x` (`v24.24.0` used in CI and containers; `agent/package.json` declares `26.x`) and `npm`
- **Required for container deployment or PostgreSQL integration tests:**
  - Podman `4.9.3` + `podman-compose` `1.0.6` *(verified)*, **or** Docker Engine + Docker Compose v2 *(manifest compatible; runtime untested on host)*
  - PostgreSQL `16` server binaries (only required locally for `test_postgres_persistence.py` and `test_live_stack_e2e.py`; SQLite works for unit/API dev)
- **Optional (for live LLM inference):**
  - OpenRouter API key (`OPENROUTER_API_KEY`) — not required when using deterministic mock mode (`QUEUEMIND_USE_MOCK_MODEL=1`)

---

## Clone and Initial Setup

```bash
git clone <repository-url>
cd QueueMind
```

### 1. Python Backend Environment

**Linux / macOS:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"
```

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

### 2. Eve Agent & Next.js Dashboard Dependencies

```bash
cd agent
npm ci
cd ..

cd web
npm ci
cd ..
```

---

## Environment Configuration

Copy the environment templates before starting services (never commit `.env` or `.env.local`):

```bash
cp .env.example .env
cp agent/.env.example agent/.env.local
cp web/.env.example web/.env.local
```

| File | Consumed By | Precedence / Notes |
| --- | --- | --- |
| `.env` | FastAPI (`pydantic-settings`) & Compose interpolation | Shell environment variables override `.env`; interpolated into Compose service `environment:` blocks |
| `agent/.env.local` | Local `eve dev` / `eve start` CLI | Ignored in container builds (`agent/.dockerignore`) |
| `web/.env.local` | Local `next dev` / `next start` | Ignored in container builds (`web/.dockerignore`) |

### Key Environment Variables

| Variable | Service(s) | Required | Default | Sensitive |
| --- | --- | --- | --- | --- |
| `QUEUEMIND_ENV` | Backend, Eve | Optional | `development` (`demo` for public hackathon deploys) | No |
| `QUEUEMIND_ENABLE_DEMO_USERS` | `scripts.seed_demo_users` | Demo CLI only | `false` (disabled by default; blocked in `production`) | No |
| `QUEUEMIND_DATABASE_URL` / `DATABASE_URL` | Backend, Migrate | Production | `sqlite:///./queuemind.db` | Yes (DSN password) |
| `QUEUEMIND_AUTH_SECRET` | Backend, Eve | **Production** (>= 32 chars) | Ephemeral (dev/test backend only) | **Yes** |
| `QUEUEMIND_AUTH_REQUIRE_ISSUER_AUDIENCE` | Backend | Optional | `false` (`true` always on Eve) | No |
| `QUEUEMIND_API_URL` | Eve, Dashboard BFF | Optional | `http://127.0.0.1:8000` (`http://backend:8000` in Compose) | No |
| `QUEUEMIND_EVE_URL` | Dashboard BFF | Optional | `http://127.0.0.1:4274` (`http://agent:4274` in Compose) | No |
| `QUEUEMIND_WEB_ORIGIN` | Dashboard BFF | Optional | `http://localhost:3000` | No |
| `QUEUEMIND_COOKIE_SECURE` | Dashboard BFF | Optional | `true` in `NODE_ENV=production`, else `false` | No |
| `QUEUEMIND_BACKEND_TIMEOUT_MS` / `QUEUEMIND_EVE_TIMEOUT_MS` | Eve, Dashboard BFF | Optional | `10000` / `30000` | No |
| `QUEUEMIND_LLM_PROVIDER` | Eve | Optional | `gateway` (`openrouter` in Compose & `agent/.env.example`) | No |
| `QUEUEMIND_AGENT_MODEL` | Eve | OpenRouter | `openai/gpt-6-luna-fast` (Gateway only) | No |
| `QUEUEMIND_MODEL_CONTEXT_WINDOW` | Eve | OpenRouter | None | No |
| `QUEUEMIND_USE_MOCK_MODEL` | Eve | Optional | `0` | No |
| `OPENROUTER_API_KEY` | Eve | Live OpenRouter | None | **Yes** |
| `QUEUEMIND_PYTHON` | Eve tests & evals | Optional | Auto-detects `.venv` or `PATH` | No |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | Compose Postgres | Password required | `queuemind` / `queuemind` / none | **Password: Yes** |
| `POSTGRES_HOST_PORT` | Compose Postgres | Optional | `5432` | No |

Full catalog of all backend, pool, rate-limit, CORS, Eve, and dashboard variables: [Environment Variables Reference](docs/reference/environment-variables.md).

---

## Running Locally

Start services in three separate terminals in this order (ensure `QUEUEMIND_AUTH_SECRET` matches between FastAPI and Eve if running authenticated Eve sessions):

### Terminal 1 — FastAPI Backend (`:8000`)

```bash
source .venv/bin/activate
python -m scripts.init_db
python -m scripts.seed

# Create an initial admin operator (scripts.seed does NOT create user accounts)
QUEUEMIND_INIT_PASS='ChangeMeStrongPass123!' python -m scripts.create_user \
  --username ops-admin \
  --display-name "Operations Admin" \
  --role admin \
  --password-env QUEUEMIND_INIT_PASS

uvicorn queuemind.api.main:app --host 127.0.0.1 --port 8000 --reload
```

### Terminal 2 — Eve Agent Channel (`:4274`)

```bash
cd agent
npx eve build --skip-sandbox-prewarm
PORT=4274 npm run start
```

### Terminal 3 — Next.js Operator Dashboard (`:3000`)

```bash
cd web
npm run dev
```

Open `http://localhost:3000/login` and sign in with the operator account created above. See [Local Development Guide](docs/development/local-development.md) for `eve dev` TUI options.

---

## Running with Mock Inference

You can run and test QueueMind completely offline without OpenRouter credentials using Eve's deterministic `mockModel` (`agent/agent/lib/model.ts`):

```bash
# In agent/.env.local (or shell env)
export QUEUEMIND_USE_MOCK_MODEL=1
```

- **How it differs from live inference:** `mockModel` returns deterministic scripted tool calls and responses for offline harness verification; it does **not** exercise real LLM reasoning, latency, or prompt robustness.
- **Verify Eve is running:** `curl -fsS http://127.0.0.1:4274/eve/v1/health` returns `{"ok":true,"status":"ready",...}`.

---

## Running with OpenRouter

1. Generate an API key in your OpenRouter account and place it only in server-side configuration (`agent/.env.local` for local runs, or root `.env` for Compose — never in `web/.env.local` or `NEXT_PUBLIC_*`):
   ```env
   QUEUEMIND_LLM_PROVIDER=openrouter
   QUEUEMIND_AGENT_MODEL=meta/muse-ember-1.1:free
   QUEUEMIND_MODEL_CONTEXT_WINDOW=1048576
   OPENROUTER_API_KEY=sk-or-v1-...
   QUEUEMIND_USE_MOCK_MODEL=0
   ```
2. Build and start Eve:
   ```bash
   cd agent
   npx eve build --skip-sandbox-prewarm
   PORT=4274 npm run start
   ```
3. Verify a real inference run with the separated live evaluation suite:
   ```bash
   cd agent
   EVE_TELEMETRY_DISABLED=1 QUEUEMIND_EVAL_LIVE=1 npm run eval:live
   ```

---

## Podman Deployment (Verified)

Validated on **Podman `4.9.3`** and **`podman-compose` `1.0.6`** as a production-mode container stack with PostgreSQL 16, Alembic migrations, and authenticated dashboard/BFF/Eve traffic (note: this is a production-mode container test, not a production infrastructure deployment).

Ensure root `.env` sets `POSTGRES_PASSWORD` and `QUEUEMIND_AUTH_SECRET` (>= 32 chars). If PostgreSQL is already running on host port `5432`, pass `POSTGRES_HOST_PORT=5433`.

```bash
podman --version
podman-compose --version
podman-compose config
podman-compose build
POSTGRES_HOST_PORT=5433 podman-compose up -d
podman-compose ps
podman-compose logs --tail=200
```

Verify running services:

```bash
curl -fsS http://127.0.0.1:8000/ready
curl -fsS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3000/login
podman exec queuemind_agent_1 node -e "fetch('http://127.0.0.1:4274/eve/v1/health').then(async r=>console.log(r.status, await r.text()))"
```

Key Podman compatibility behaviors in [docker-compose.yml](docker-compose.yml) and [agent/Dockerfile](agent/Dockerfile):
- Qualified registry prefixes (`docker.io/library/postgres:16-alpine`, `localhost/queuemind-*:latest`) prevent Podman short-name resolution errors.
- [agent/.dockerignore](agent/.dockerignore) + `rm -rf .output .output.eve-backup-* .eve` before `npx eve build --skip-sandbox-prewarm` avoids overlayfs `EXDEV` cross-layer rename errors.
- `CMD-SHELL` healthchecks work cleanly under `podman-compose` 1.0.6.
- `migrate` polls PostgreSQL before running `alembic upgrade head` and exits (`Exited (0)`); `backend` polls `SELECT version_num FROM alembic_version` against repository heads (`c7d8e9f0a1b2`) before starting `uvicorn`, avoiding Podman 4.9.3's `--requires` graph bug on exited one-shot dependencies.

Shutdown and cleanup:

```bash
# Non-destructive stop (retains postgres_data volume)
podman-compose down
```

> **Warning:** `podman-compose down -v` **permanently destroys** `postgres_data` and all persisted records. See [Podman Deployment Guide](docs/deployment/podman.md) for seeding and restart details.

---

## Docker Deployment

```bash
docker compose config
docker compose build
docker compose up -d
docker compose ps
docker compose logs --tail=200
```

> **Verification Disclosure:** Docker Engine (`docker` CLI) is not installed on the validation host, so Docker Compose build/runtime execution has **not** been tested directly. Only Podman `4.9.3` / `podman-compose` `1.0.6` runtime verification was performed. See [Docker Deployment Guide](docs/deployment/docker.md).

---

## First Login and Seeded Data

Inspecting [scripts/seed.py](scripts/seed.py) confirms:
- `python -m scripts.seed` idempotently inserts **7 fictional customers, 8 complaint messages, and 7 consolidated cases (`CASE-0001`–`CASE-0007`)** into the `default` tenant (`CASE-0003` represents a safety hazard; `CASE-0001` consolidates two chronological messages).
- **Zero default user accounts or passwords are created by `scripts.seed` or during FastAPI startup.**

### Public Hackathon Demo Accounts (Non-Production Demo Deployments Only)

> **Security Warning:** The credentials below are **public, intentionally shared credentials** for hackathon judges, evaluators, and teammates using the **isolated synthetic-data demo deployment**. **Never** provision these accounts in a real production environment (`scripts.seed_demo_users` explicitly rejects `QUEUEMIND_ENV=production` and is disabled by default).

| Role | Username | Password | Scope / Permissions Summary |
| --- | --- | --- | --- |
| `admin` | `demo-admin` | `QueueMindDemo2026!` | Full tenant admin (`GET/POST /users`, `/admin`, `/audit`, approvals, mock executions) |
| `ops_lead` | `demo-ops` | `QueueMindDemo2026!` | Approvals, P0/P1 closure, `GET /audit/logs`, `GET /audit/verify`, `GET /metrics` |
| `support_manager` | `demo-manager` | `QueueMindDemo2026!` | Case assignment, P0/P1/`ESCALATED` closure, `GET /users`, approval decisions & mock execution |
| `support_agent` | `demo-agent` | `QueueMindDemo2026!` | Queue/cases read, run deterministic assessments, propose approvals (cannot approve/assign/admin) |
| `support_agent` | `demo-agent-2` | `QueueMindDemo2026!` | Second support agent account for multi-operator triage & anti-self-approval demos |

#### Provisioning Against the Shared PostgreSQL Deployment

Provisioning demo accounts on a local laptop (`sqlite:///./queuemind.db`) does **not** make them available on the shared deployment. Run the idempotent provisioner explicitly against the **shared PostgreSQL database** configured for the hackathon demo deployment (`QUEUEMIND_ENV=demo` + `QUEUEMIND_ENABLE_DEMO_USERS=true`):

```bash
# Against a shared PostgreSQL deployment (replace credentials/host with your isolated demo RDS/PostgreSQL DSN):
QUEUEMIND_ENV=demo \
QUEUEMIND_ENABLE_DEMO_USERS=true \
DATABASE_URL="postgresql+psycopg://queuemind:<db-password>@<shared-db-host>:5432/queuemind" \
  python -m scripts.seed_demo_users

# Or inside an existing Compose deployment running with QUEUEMIND_ENV=demo:
docker compose exec -e QUEUEMIND_ENABLE_DEMO_USERS=true backend python -m scripts.seed_demo_users
# Podman Compose equivalent:
podman exec -e QUEUEMIND_ENABLE_DEMO_USERS=true queuemind_backend_1 python -m scripts.seed_demo_users
```

Provisioning behavior guaranteed by [scripts/seed_demo_users.py](scripts/seed_demo_users.py):
- Hashes passwords via salted PBKDF2-HMAC-SHA256 (`600,000` iterations); plaintext passwords are never stored.
- Safely idempotent on repeated runs and never overwrites existing user passwords or roles.
- Fails closed by default (`QUEUEMIND_ENABLE_DEMO_USERS` unset/`false`) and rejects execution when `QUEUEMIND_ENV=production`.
- Keeps external refund, order cancellation, and social reply adapters strictly in non-executing mock mode (`real_side_effect=false`).

### Dedicated Admin Provisioning (Private / Staging / Production)

For private local setups or non-demo environments, provision a unique admin operator explicitly:

```bash
QUEUEMIND_INIT_PASS='<strong-password-min-8-chars>' .venv/bin/python -m scripts.create_user \
  --username ops-admin \
  --display-name "Operations Admin" \
  --role admin \
  --password-env QUEUEMIND_INIT_PASS
```

Available roles (`UserRole`):
- `support_agent`: Read queue/cases, run assessments, propose approvals, update non-critical statuses.
- `support_manager`: All agent permissions plus case assignment, P0/P1/`ESCALATED` closure (with reason), operator directory read (`GET /users`), approval decisions, and mock executions.
- `ops_lead`: All manager permissions plus global `/audit/logs`, `/audit/verify`, and `/metrics`.
- `admin`: All ops lead permissions plus user provisioning (`POST /users`).

Once logged in as `admin`, create dedicated accounts via `/admin` (or `scripts.create_user`) and rotate or avoid demo credentials in any non-demo environment.

---

## Hackathon Demo Walkthrough & Operator Workflow

To evaluate RBAC, anti-self-approval, HITL governance, and deterministic safety prioritization against the shared deployed demo instance (`http://<deployed-host>:3000/login` or local `http://localhost:3000/login`):

1. **Initial Login (`/login`):** Sign in with `demo-agent` / `QueueMindDemo2026!` (leave Tenant Slug blank or enter `default`). Confirm `Support Agent` role badge and restricted navigation (`Admin` and `Audit` remain blocked by backend RBAC).
2. **Verify Deterministic Safety Prioritization (`/`):** Confirm safety hazard `CASE-0003` is ranked `P0_CRITICAL` above emotional/delivery complaints regardless of sentiment.
3. **Investigate & Propose Action (`/cases/[caseRef]` & `/assistant`):** Open `CASE-0001` or `CASE-0004`, inspect `Verified` vs. `Unverified` social identities, re-run assessment, or ask Eve in `/assistant` to submit a refund/cancellation approval proposal (`request_action_approval` pauses at Eve's HITL confirmation card and creates a `PENDING` backend approval).
4. **Test Anti-Self-Approval & Reviewer Separation:** Log out and sign in as `demo-manager` / `QueueMindDemo2026!`. Note that `demo-manager` can approve `demo-agent`'s `PENDING` request, trigger mock execution (`Idempotency-Key`, `real_side_effect=false`), and assign `P0`/`P1` cases, while self-approval on a requester's own proposal is blocked (`403`).
5. **Audit Ledger & Integrity (`demo-ops` / `demo-admin`):** Sign in as `demo-ops` (`QueueMindDemo2026!`) and visit `/audit` to inspect tenant audit events and run **Verify Hash Chain** (`GET /audit/verify`).
6. **Operator Management (`demo-admin` only):** Sign in as `demo-admin` (`QueueMindDemo2026!`) and visit `/admin` to view tenant users (without any password hashes) and provision additional evaluator accounts via `POST /users`.

---

## Testing

```bash
# 1. Python suite (unit, intelligence, RBAC/tenancy, governance, PostgreSQL 16, live stack E2E) & linter
.venv/bin/pytest -q
.venv/bin/ruff check .

# 2. Backend PostgreSQL integration & live multi-service E2E tests individually
.venv/bin/pytest tests/database/test_postgres_persistence.py -v
.venv/bin/pytest tests/integration/test_live_stack_e2e.py -v

# 3. Deterministic intelligence benchmark (40 synthetic + regression scenarios)
.venv/bin/python -m scripts.run_benchmark

# 4. Eve agent typecheck, Node tests, build & offline mock evaluations (separate from live)
cd agent
npm run typecheck
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_PYTHON=../.venv/bin/python npm test
npx eve build --skip-sandbox-prewarm
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --exclude-tag live --verbose

# 5. Live OpenRouter evaluations (requires real credentials in agent/.env.local)
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=0 QUEUEMIND_EVAL_LIVE=1 npx eve eval live --max-concurrency 2 --verbose
cd ..

# 6. Next.js dashboard typecheck, lint, Vitest unit/component tests & production build
cd web
npm run typecheck
npm run lint
npm test
npm run build
```

See [Testing Guide](docs/development/testing.md) and [Evaluation Report](docs/development/evaluation.md).

---

## API & Operational Endpoints

- **FastAPI System & Auth:** `GET /health`, `GET /ready`, `GET /metrics` (`ops_lead`/`admin`), `POST /auth/token`, `GET /auth/me`, `GET|POST /users`
- **FastAPI Queue & Cases:** `GET /queue`, `GET /analytics/summary`, `GET /cases`, `GET /cases/{case_id}`, `GET /cases/{case_id}/messages`, `POST /cases/{case_id}/assess`, `GET /cases/{case_id}/assessments`, `GET /cases/{case_id}/audit`, `POST /cases/{case_id}/assign`, `POST /cases/{case_id}/status`
- **FastAPI Approvals & Audit:** `GET /approvals`, `GET|POST /cases/{case_id}/approvals`, `POST /approvals/{approval_id}/decision`, `POST /approvals/{approval_id}/execute`, `GET /cases/{case_id}/executions`, `GET /audit/logs`, `GET /audit/verify`
- **Eve HTTP Channel (`:4274`):** `GET|HEAD /eve/v1/health`, `GET /eve/v1/info`, `POST /eve/v1/session`, `POST /eve/v1/session/{id}`, `POST /eve/v1/session/{id}/{cancel|compact|clear|end|reset}`, `GET /eve/v1/session/{id}/stream`, `GET /eve/v1/session/{id}/descendants/stream`
- **Next.js BFF (`:3000`):** `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout`, `/api/backend/[...path]`, `/api/eve/[...path]`

Detailed contracts and RBAC rules: [API Reference](docs/reference/api.md).

---

## Security Model

QueueMind implements PBKDF2-HMAC-SHA256 (`600,000` iterations) passwords, HS256 JWTs (`iss="queuemind-api"`, `aud="queuemind"`, configurable TTL), `HttpOnly` + `SameSite=Lax` BFF cookies, `Origin` + `X-CSRF-Token` mutation checks, an in-memory server-side Eve token vault, four-role server-enforced RBAC with anti-self-approval, `tenant_id` scoping (`404` on cross-tenant IDOR), sliding-window rate limiting (`429`), request size limits (`413`), SHA-256 hash-chained `audit_logs`, HITL `always()` gating, prompt-injection refusal rules, and automatic secret redaction in logs and audit details.

Full architecture and limits: [Security & Multi-Tenancy](docs/architecture/security.md).

---

## Troubleshooting

Common failure modes (e.g., `/ready` `503` vs `/health` `200`, unmigrated `users` table `503`, `QUEUEMIND_PYTHON` `ENOENT`, OpenRouter context window errors, Podman short-name resolution, Eve `EXDEV` overlayfs builds, port `5432` conflicts, and failed audit checks) are documented with exact fixes in [Troubleshooting Guide](docs/reference/troubleshooting.md).

---

## Known Limitations

- **External integrations are mocked:** All adapter executions return `real_side_effect=false`; no real refunds, order cancellations, or social posts are executed.
- **Process-local state:** `SlidingWindowRateLimiter`, `/metrics`, and Eve's `verifiedTokenVault` reside in process memory; horizontal scaling requires Redis/shared session infrastructure.
- **Audit immutability boundary:** SQLAlchemy ORM hooks block updates/deletes and `/audit/verify` detects tampering, but PostgreSQL database roles must revoke `UPDATE`/`DELETE` on `audit_logs` to block direct SQL modifications.
- **Docker runtime untested:** Container tests verified Podman `4.9.3` / `podman-compose` `1.0.6` in production-mode container runs; Docker Engine remains untested on this host.
- **Mock vs live inference:** Full-stack E2E (`test_live_stack_e2e.py`) and mock Eve evals use `QUEUEMIND_USE_MOCK_MODEL=1`; live OpenRouter LLM testing is executed separately via `eval:live`.

Full list: [Known Limitations](docs/reference/limitations.md).

---

## Project Structure

```text
QueueMind/
├── queuemind/          # FastAPI backend, deterministic intelligence, security, audit, DB models, mocks
├── alembic/            # Alembic database migration environment & revisions
├── scripts/            # CLI utilities (init_db, seed, seed_demo_users, create_user, verify_audit, run_benchmark)
├── tests/              # Python unit, intelligence, security, governance, Postgres & E2E tests
├── agent/              # Vercel Eve 1.11.0 agent, tools, specialist subagents, channel auth, tests & evals
├── web/                # Next.js 16 operator dashboard & same-origin BFF
├── docs/               # Architecture, development, deployment & reference documentation
├── .github/workflows/  # CI pipeline (python-backend, eve-agent, nextjs-dashboard)
├── docker-compose.yml  # Multi-service Compose stack (postgres, migrate, backend, agent, web)
├── Dockerfile          # Backend/migrate container image
├── pyproject.toml      # Python project & tool configuration
├── CONTRIBUTING.md     # Development workflow & quality gates
└── SECURITY.md         # Security boundaries & credential hygiene
```

---

## Contribution and License

- See [CONTRIBUTING.md](CONTRIBUTING.md) for development workflow and required checks.
- See [SECURITY.md](SECURITY.md) for security controls and credential handling guidelines.
- No `LICENSE` file is currently included in this repository.
