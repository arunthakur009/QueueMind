# QueueMind AI

QueueMind AI is a deterministic complaint intelligence and human-in-the-loop operations platform built for **Problem 22: "The Angry Customer Queue"**. It prioritizes **actual customer safety, legal exposure, and suspected fraud risk** above emotional tone, arrival order, or social-media follower counts.

> **Disclaimer:** Seeded Problem 22 records (`CASE-0001`..`CASE-0007`) and synthetic benchmark scenarios are fictional demonstration/evaluation fixtures. External payment, order-management, and social publishing adapters are non-executing mock interfaces; **live refunds, order cancellations, and public social posts are not implemented**.

---

## Architecture Overview

```text
Operator / Support Lead
      │
      ▼
Vercel Eve Runtime (agent/, Node 24+, AI SDK 7, OpenRouter / Gateway)
  ├── agent/agent.ts               (QueueMind Operations Agent + HITL approval gate)
  ├── agent/instructions.md        (Safety rules + conditional specialist delegation)
  ├── agent/lib/backend.ts         (Bearer auth, correlation IDs, bounded GET/assess retries)
  ├── agent/tools/*.ts             (Typed defineTool + Zod wrappers; Idempotency-Key on approvals)
  └── agent/subagents/             (safety_risk_specialist, case_investigation_specialist)
      │  HTTPS/HTTP + Bearer JWT + X-Correlation-ID
      ▼
FastAPI Backend (queuemind/api/main.py)
  ├── Security & Isolation         (queuemind/security/: PBKDF2, HS256 JWT, RBAC, tenant scoping, 429/413)
  ├── Intelligence Engine          (queuemind/intelligence/: deterministic classifier, risks, P0–P4)
  ├── Tamper-Evident Audit Ledger  (queuemind/audit/: SHA-256 hash chain + ORM immutability)
  ├── Safe Action Boundaries       (queuemind/integrations/: typed interfaces + non-executing mocks)
  └── Observability                (queuemind/observability/: JSON logs + p50/p95/max metrics)
      │
      ▼
SQLAlchemy 2.x + Alembic Migrations (PostgreSQL 16 production / SQLite local dev)
```

---

## Core Domain & Persistence Layer

- **`Tenant`** (`tenants`) & **`User`** (`users`): Organization boundary and DB-backed RBAC identities (`support_agent`, `support_manager`, `ops_lead`, `admin`) with PBKDF2-HMAC-SHA256 salted password hashes.
- **`Customer` & `CustomerIdentity`**: Multi-channel customer tracking where social handles keep `verified=False` unless verified.
- **`ComplaintMessage`**: Immutable raw inbound complaint messages (`email`, `website_chat`, `instagram`, `x`) preserving original text, attachments metadata, and flexible JSON metadata.
- **`Case` & `CaseMessage`**: Tenant-scoped consolidated support issues linking multi-message histories (`PRIMARY`, `FOLLOW_UP`, `DUPLICATE`, `CROSS_CHANNEL`).
- **`RiskAssessment`**: Persisted category/priority outputs, sourced evidence (`customer_message`, `company_record`, `attachment_metadata`, `system_inference`), missing info, and human-review requirement.
- **`Approval` & `ExternalActionExecution`**: Strict separation of recommendation -> `PENDING` approval -> server-enforced human `APPROVED`/`REJECTED` -> idempotent mock `EXECUTION_INITIATED` -> `EXECUTION_SUCCEEDED`/`EXECUTION_FAILED`.
- **`AuditLog`**: Per-tenant SHA-256 hash-chained audit trail with monotonic `sequence_number`, `prev_hash`, `record_hash`, secret redaction, and `before_flush` immutability protection.

---

## Environment Configuration

Copy `.env.example` and `agent/.env.example` before running locally (never commit `.env` or `agent/.env.local`):

```bash
cp .env.example .env
cp agent/.env.example agent/.env.local
```

| Variable | Description | Default / Requirement |
|---|---|---|
| `QUEUEMIND_ENV` | `development`, `test`, or `production` | `development` |
| `DATABASE_URL` / `QUEUEMIND_DATABASE_URL` | SQLite or PostgreSQL (`postgresql+psycopg://...`) URL | `sqlite:///./queuemind.db` (PostgreSQL required in production) |
| `QUEUEMIND_AUTH_SECRET` | HS256 JWT signing secret (>= 32 chars required in production) | Ephemeral dev/test fallback |
| `QUEUEMIND_TOKEN_TTL_SECONDS` | JWT access token lifetime in seconds | `3600` |
| `QUEUEMIND_CORS_ORIGINS` | Explicit allowed CORS origins | `["http://localhost:3000"]` |
| `QUEUEMIND_MAX_REQUEST_BYTES` | Maximum write request body size | `262144` |
| `QUEUEMIND_RATE_LIMIT_REQUESTS` / `_AUTH_` | Sliding-window request caps per minute | `120` API / `20` `/auth/token` |
| `QUEUEMIND_DB_POOL_SIZE` / `_STATEMENT_TIMEOUT_MS` | PostgreSQL pool sizing & query timeout | `10` / `5000` ms |
| `QUEUEMIND_API_URL` | FastAPI base URL used by Eve tools | `http://127.0.0.1:8000` |
| `QUEUEMIND_BACKEND_USERNAME` / `_PASSWORD` | Service account credentials exchanged via `/auth/token` | Optional if `QUEUEMIND_BACKEND_TOKEN` set |
| `QUEUEMIND_LLM_PROVIDER` | `openrouter` or `gateway` | `gateway` |
| `QUEUEMIND_AGENT_MODEL` | Model slug (required for `openrouter`) | `openai/gpt-6-luna-fast` (gateway) |
| `QUEUEMIND_MODEL_CONTEXT_WINDOW` | Integer context limit (required for `openrouter`) | Unset |
| `OPENROUTER_API_KEY` | OpenRouter credential in `agent/.env.local` | Never commit |
| `QUEUEMIND_USE_MOCK_MODEL` | Force offline mock-model driver (`1`/`0`) | `0` |

---

## Local Setup, Migrations & User Provisioning

### 1. Python Environment

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

### 2. Database Initialization, Migrations & Seed Data

```bash
# Apply Alembic migrations (migrations/versions/d8c4f10ab7a3 & 52256634f0c9)
.venv/bin/python -m alembic upgrade head

# Or initialize tables & seed the 7 Problem 22 cases / 8 messages (idempotent)
.venv/bin/python -m scripts.init_db
.venv/bin/python -m scripts.seed

# Provision authenticated RBAC users (never hardcode production passwords)
QUEUEMIND_PASS='<strong-password>' .venv/bin/python -m scripts.create_user \
  --username ops-lead --display-name "Ops Lead" --role ops_lead --password-env QUEUEMIND_PASS

# Verify tamper-evident audit hash chain integrity
.venv/bin/python -m scripts.verify_audit
```

### 3. Run FastAPI Backend, Eve Agent & Operator Dashboard

Requires **Node.js 24+** (`nvm use 24`) for `eve@1.11.0` and `web/` Next.js 16.

```bash
# Terminal 1: Start FastAPI backend
.venv/bin/uvicorn queuemind.api.main:app --reload

# Terminal 2: Validate, build, and start Eve runtime (port 4274 matches web QUEUEMIND_EVE_URL)
cd agent
npm run typecheck
EVE_TELEMETRY_DISABLED=1 npx eve build --skip-sandbox-prewarm
PORT=4274 npm run start

# Terminal 3: Start Next.js Operator Dashboard BFF
cd web
cp .env.example .env.local
npm install && npm run build && npm run start
```

---

## FastAPI Endpoints & Eve Tools

### HTTP Endpoints (`queuemind/api/main.py`)

| Method | Endpoint | Auth / Role | Purpose |
|---|---|---|---|
| `GET` | `/health` | Public | Liveness + quick DB probe (`503` on DB failure) |
| `GET` | `/ready` | Public | Readiness + production config + DB validation |
| `POST` | `/auth/token` | Public (rate-limited) | Verify credentials and issue signed Bearer JWT |
| `GET` | `/auth/me` | Authenticated | Return verified user, role, and tenant context |
| `POST` | `/users` | `admin` | Provision tenant-scoped RBAC user |
| `GET` | `/users` | `support_manager`, `ops_lead`, `admin` | Tenant-scoped operator directory (no secret fields) |
| `GET` | `/metrics` | Authenticated | Tenant-scoped request counts, p50/p95/max latencies, queue size |
| `GET` | `/audit/verify` | `ops_lead`, `admin` | Verify tenant audit hash chain integrity |
| `GET` | `/audit/logs` | `ops_lead`, `admin` | Paginated tenant audit explorer (`action`, `case_id`, `actor_id`) |
| `GET` | `/cases`, `/cases/{id}`, `/cases/{id}/messages` | Authenticated | Tenant-scoped cases & chronological messages |
| `GET` | `/cases/{id}/audit` | Authenticated | Chronological hash-chained audit timeline for a case |
| `POST` | `/cases/{id}/assign` | `support_manager`, `ops_lead`, `admin` | Assign validated `SupportTeam` and/or active tenant operator |
| `POST` | `/cases/{id}/status` | Authenticated (manager+ for P0/P1 closure) | Validated workflow transitions preserving priority & `resolved_at` |
| `POST` | `/cases/{id}/assess`, `GET` `/cases/{id}/assessments` | Authenticated | Deterministic assessment execution & history |
| `GET` | `/queue`, `/analytics/summary` | Authenticated | Prioritised queue (`P0`->`P4`, filterable) & queue summary |
| `GET` | `/approvals` | Authenticated | Tenant-wide paginated approvals inbox + execution state |
| `POST` | `/cases/{id}/approvals`, `GET` `/cases/{id}/approvals` | Authenticated | Idempotent `PENDING` HITL approval proposal |
| `POST` | `/approvals/{id}/decision` | `support_manager`, `ops_lead`, `admin` | Server-enforced, anti-self-approval atomic decision (`409` duplicate, `410` expired) |
| `POST` | `/approvals/{id}/execute`, `GET` `/cases/{id}/executions` | `support_manager`, `ops_lead`, `admin` | Idempotent execution through safe mock adapter boundary |

### Eve Tools (`agent/agent/tools/`)

- `list_cases`, `get_case_details`, `get_case_history`, `assess_case`, `get_priority_queue`, `get_queue_summary`
- `request_action_approval` — HITL-gated (`approval: always()`) with client `Idempotency-Key`; records `PENDING` approvals only.

---

## Testing, Benchmarks & Evaluations

```bash
# Python full suite (PostgreSQL 16 integration, security/tenancy, audit, reliability, adapters, intelligence)
.venv/bin/pytest -v
.venv/bin/ruff check .

# Deterministic intelligence benchmark (32 Phase 3 baseline + 8 Phase 4 regressions)
.venv/bin/python -m scripts.run_benchmark

# TypeScript compilation, unit tests, and Eve offline/live evaluations
cd agent
npm run typecheck
npm test
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --exclude-tag live
npm run eval:live    # requires OPENROUTER_API_KEY + model config in agent/.env.local
```

---

## Seed Dataset Summary (7 Consolidated Cases, 8 Messages)

| Case | Customer | Messages | Channel(s) | Category | Priority |
|---|---|---|---|---|---|
| `CASE-0001` | Arun Prakash | 2 (10 min apart, synthetic timestamps) | `email` | `CANCELLATION` | `P3_NORMAL` |
| `CASE-0002` | `@divya.cooks` | 1 | `instagram` | `PRODUCT_DEFECT` | `P2_ELEVATED` |
| `CASE-0003` | Lakshmi R. | 1 | `website_chat` | `PRODUCT_SAFETY` | `P0_CRITICAL` |
| `CASE-0004` | Mohit Jain | 1 | `email` | `REFUND` | `P3_NORMAL` |
| `CASE-0005` | `@techwithsam` | 1 | `x` | `FRAUD` | `P1_HIGH` |
| `CASE-0006` | Sunita | 1 | `website_chat` | `GENERAL` | `P4_LOW` |
| `CASE-0007` | A law firm | 1 (legal notice metadata) | `email` | `LEGAL` | `P1_HIGH` |

---

## Deployment & Documentation

- [Phase 4 Implementation Plan](docs/phase-4-implementation-plan.md)
- [Phase 4 Security Model](docs/phase-4-security-model.md)
- [Phase 4 Deployment & Operations Runbook](docs/phase-4-deployment.md)
- [Phase 4 Evaluation & Hardening Report](docs/phase-4-evaluation.md)
- [Phase 5 Stage 1 Backend Endpoints](docs/phase-5-stage-1-backend.md)
- [Phase 5 Stage 2 Eve Channel Auth](docs/phase-5-stage-2-eve-auth.md)
- [Phase 5 Stage 3 Frontend Foundation](docs/phase-5-stage-3-frontend-foundation.md)
- [Phase 5 Stage 4 Queue & Case Workspace](docs/phase-5-stage-4-dashboard.md)
- [Phase 5 Stage 5 Assistant, Audit & Admin](docs/phase-5-stage-5-assistant-audit-admin.md)
- [Phase 5 Stage 6 Integration & Deployment Validation](docs/phase-5-stage-6-integration-deployment.md)

### Implemented vs. Planned Boundaries & Known Limitations

- **Implemented:** Deterministic P0–P4 intelligence, PostgreSQL 16 schema/migrations/pooling, multi-tenant isolation, RBAC & JWT auth, hash-chained audit ledger (`scripts.verify_audit`), resilient Eve HTTP client + `useEveAgent` assistant UI, Next.js BFF operator dashboard (`/`, `/cases/[caseRef]`, `/assistant`, `/audit`, `/admin`), typed non-executing mock external action adapters, structured JSON logging, and `/metrics`.
- **Planned (Out of Scope):** Live PSP/OMS/social webhooks, distributed Redis rate limiting, PostgreSQL Row-Level Security (RLS), and OIDC/SSO.
- **Host Note:** Docker & Compose configs (`Dockerfile`, `agent/Dockerfile`, `web/Dockerfile`, `docker-compose.yml`) are provided and statically audited, but were not runtime-executed on this host because Docker Engine is not installed. PostgreSQL 16 migrations and live multi-service E2E tests (`FastAPI + Eve + Next.js`) were executed directly against a local PostgreSQL 16.15 server.
