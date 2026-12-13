# QueueMind AI

**AI-powered, multi-channel customer complaint intelligence, verification, and human-in-the-loop resolution platform.**

QueueMind AI consolidates incoming support complaints across Website Chat, Email, Instagram, and X into a single tenant-isolated triage queue, prioritises cases by verified safety, legal, and fraud risk rather than anger or arrival order, verifies claims against backend records, and drafts evidence-grounded customer replies gated behind human approval.

---

## Problem Statement

Customer support queues fail when high-volume channels (Website Chat, Email, Instagram, X) are triaged in arrival order or by loudest sentiment:

- **Critical hazards get buried:** A calm chat message reporting a sparking geyser with small children at home (`P0_CRITICAL`) can sit behind an all-caps social rant about a mixer defect.
- **Unverified identities blur accountability:** Public `@handles` and forwarded emails cannot be merged blindly into verified customer profiles.
- **Repeated and shifting requests cause wrong actions:** A customer may ask for delivery status, switch to cancellation 10 minutes later, or withdraw a refund request before execution.
- **Unbounded AI replies create real liability:** LLMs must never claim a refund reached a customer's bank based solely on an internal flag, give unsafe troubleshooting advice on electrical hazards, or trigger real refunds and public replies without human authorization.

QueueMind AI solves this by keeping **deterministic risk intelligence, RBAC, tenant isolation, approval state machines, and audit logging in Python FastAPI**, while orchestrating investigation, verification, and response drafting through **Vercel Eve** behind strict Human-in-the-Loop (HITL) and policy boundaries.

---

## Hackathon Demo Login

> **Non-Production Public Credentials:** The accounts below are for isolated hackathon evaluation and local synthetic-data testing only. They are disabled by default and **strictly rejected when `QUEUEMIND_ENV=production`**.

| Role | Username | Password | Scope & Purpose |
| --- | --- | --- | --- |
| `admin` | `demo-admin` | `QueueMindDemo2026!` | Full operator workspace, global audit logs & hash-chain verify, user provisioning (`/admin`). |
| `ops_lead` | `demo-ops` | `QueueMindDemo2026!` | Queue triage, approvals & mock execution, global audit explorer (`/audit`), metrics. |
| `support_manager` | `demo-manager` | `QueueMindDemo2026!` | Case assignment, P0/P1/`ESCALATED` closure, approval & response draft decisions/simulated delivery. |
| `support_agent` | `demo-agent` | `QueueMindDemo2026!` | Queue triage, Eve assistant, risk reassessment, drafting responses & proposing approvals (cannot self-approve). |
| `support_agent` | `demo-agent-2` | `QueueMindDemo2026!` | Secondary agent for multi-operator workflow and cross-user separation-of-duties checks. |

- **Default tenant slug:** `default` (leave blank or enter `default` on `/login`).
- **Separation of duties:** An operator (`demo-agent`) can propose an approval or save a response draft, and a **different** manager/lead/admin (`demo-manager`, `demo-ops`, or `demo-admin`) must approve it and trigger simulated execution/delivery.

---

## Provision Demo Users

Demo accounts are **not** seeded automatically at server startup. Provision them idempotently against your configured database before signing in:

```bash
QUEUEMIND_ENV=demo QUEUEMIND_ENABLE_DEMO_USERS=true .venv/bin/python -m scripts.seed_demo_users
```

Example output on a fresh database:

```text
Demo user provisioning report (tenant=default, env=demo):
  - [created] demo-admin (role=admin, id=...)
  - [created] demo-ops (role=ops_lead, id=...)
  - [created] demo-manager (role=support_manager, id=...)
  - [created] demo-agent (role=support_agent, id=...)
  - [created] demo-agent-2 (role=support_agent, id=...)
Completed: created=5, existing=0, total=5
```

- **Idempotent:** Re-running reports `[existing]` (`created=0, existing=5`) and never creates duplicates or overwrites existing passwords/roles.
- **SQLite vs. Shared PostgreSQL:** By default `.venv/bin/python -m scripts.seed_demo_users` targets `DATABASE_URL` / `QUEUEMIND_DATABASE_URL` (`sqlite:///./queuemind.db` locally). To provision against a shared Compose/PostgreSQL deployment, pass the PostgreSQL DSN or execute inside the running `backend` container (`QUEUEMIND_ENV=demo`):

```bash
# Docker Compose / Podman Compose (`backend` container running with QUEUEMIND_ENV=demo)
docker compose exec -e QUEUEMIND_ENABLE_DEMO_USERS=true backend python -m scripts.seed_demo_users

# Or directly from a workstation targeting PostgreSQL
QUEUEMIND_ENV=demo QUEUEMIND_ENABLE_DEMO_USERS=true \
  DATABASE_URL="postgresql+psycopg://queuemind:<password>@<host>:5432/queuemind" \
  .venv/bin/python -m scripts.seed_demo_users
```

---

## Overview & Key Capabilities

1. **Multi-Channel Complaint Intake ([queuemind/intake/](queuemind/intake/)):**
   - Normalized intake adapters for **Website Chat** (`X-WebChat-Token` or authenticated JWT), **Email** (`X-QueueMind-Signature` HMAC + strict SPF/DKIM/DMARC alignment policy), **Instagram** (`X-Hub-Signature-256` + `hub.challenge`), and **X** (`X-Twitter-Webhooks-Signature` + `crc_token`).
   - Fail-closed tenant mapping, attachment metadata allowlisting (no binary blobs, no inline execution, path-traversal/SSRF checks), durable webhook ledger (`inbound_webhook_events`), and concurrent idempotent ingestion.
2. **Deterministic Complaint Intelligence ([queuemind/intelligence/](queuemind/intelligence/)):**
   - Pure-Python classification across 9 categories (`PRODUCT_SAFETY`, `PRODUCT_DEFECT`, `DELIVERY`, `REFUND`, `CANCELLATION`, `INSTALLATION`, `LEGAL`, `FRAUD`, `GENERAL`), independent `RiskType` extraction, explainable natural-language summaries, and `P0_CRITICAL`–`P4_LOW` priority rules with P0 safety lock and changing-intent guards (`intent_guard.py`).
   - Distinguishes immediate electrical/fire/injury hazards from benign household context mentions (e.g., `"small kids"` without a hazard does not falsely trigger `P0_CRITICAL`).
3. **Vercel Eve Agent & Four Specialist Subagents ([agent/](agent/README.md)):**
   - **Root Operations Agent:** Triage, explanation, specialist routing, and HITL action proposals (`request_action_approval` gated by `approval: "user-approval"` + `always()`).
   - **`safety_risk_specialist`:** Evaluates electrical, fire, physical safety, legal, and fraud indicators.
   - **`case_investigation_specialist`:** Consolidates cross-channel message histories, duplicates, and refund/order timelines.
   - **`verification_specialist` (read-only):** Compares customer claims against stored order, refund, installation, and service-history records (`verified`, `contradicted`, `unverified`, `unavailable`).
   - **`response_drafting_specialist`:** Drafts evidence-grounded replies validated deterministically against policy violations, unsafe P0 usage advice, fabricated bank-settlement claims, internal credential leaks, and intent drift ([queuemind/responses/](queuemind/responses/)).
4. **Human-in-the-Loop Approvals, Simulated Delivery & Tamper-Evident Audit:**
   - `PENDING` -> `APPROVED` / `REJECTED` workflow with anti-self-approval (`403 Forbidden`), conditional atomic SQL transitions (`409 Conflict` on races), TTL expiry (`410 Gone`), mandatory `Idempotency-Key` on execution/delivery, and SHA-256 hash-chained `audit_logs` verified via `GET /audit/verify` or `scripts.verify_audit`.
5. **Operator Dashboard & BFF ([web/](web/README.md)):**
   - Next.js App Router dashboard on port `3000` with `HttpOnly` JWT cookies (`qm_session`), CSRF protection (`Origin` + `X-CSRF-Token`), allowlisted BFF proxies (`/api/backend/*`, `/api/eve/*`), live priority queue (`/`), case workspace with verification & draft lifecycle (`/cases/[caseRef]`), streaming `useEveAgent` copilot (`/assistant`), global audit explorer (`/audit`), and operator provisioning (`/admin`).

---

## Architecture

```mermaid
flowchart LR
    Channels["Intake Channels<br/>Web Chat / Email / Instagram / X"] -->|Signed Webhooks or Token| FastAPI["FastAPI Backend<br/>queuemind/, :8000"]
    Browser["Operator Browser"] -->|Same-Origin HttpOnly Cookie + CSRF| NextBFF["Next.js Dashboard & BFF<br/>web/, :3000"]
    NextBFF -->|"/api/backend/* (Bearer JWT + X-Correlation-ID)"| FastAPI
    NextBFF -->|"/api/eve/* (Bearer JWT + NDJSON Stream)"| Eve["Vercel Eve Runtime<br/>agent/, :4274"]
    Eve -->|"Root + 4 Specialists (14 Typed Tools + Caller JWT)"| FastAPI
    FastAPI -->|"SQLAlchemy 2.x + Alembic"| DB[("PostgreSQL 16 / SQLite")]
    Eve -->|"AI SDK 7 (OpenRouter / Gateway / Mock)"| LLM["LLM Provider"]
```

| Layer | Directory | Ownership |
| --- | --- | --- |
| Backend & Intelligence | [queuemind/](queuemind/) | Authoritative deterministic classification, risk/priority rules, verification helpers, draft validator, RBAC, tenant isolation, audit hash chain, and mock external adapters. |
| Agent Runtime | [agent/](agent/) | Vercel Eve `1.11.0` HTTP channel (`/eve/v1/*`), HS256 JWT `verifiedTokenVault`, root agent, 4 specialist subagents, typed FastAPI tools, and HITL `always()` gates. |
| Operator Dashboard & BFF | [web/](web/) | Next.js `16` operator UI, `HttpOnly` cookie session management, CSRF validation, and allowlisted BFF proxies to FastAPI and Eve. |

---

## Local Setup & Running All Services

### Prerequisites

- **Python `3.12+`**
- **Node.js `24+`** (validated on `24.24.0` and `26.x`; `agent/package.json` targets `26.x`)
- **Optional:** PostgreSQL `16` or Docker / Podman Compose for containerized runs

### 1. Backend Setup, Database Seed & Demo Accounts (`Terminal 1`)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
.venv/bin/python -m scripts.init_db
.venv/bin/python -m scripts.seed
QUEUEMIND_ENV=demo QUEUEMIND_ENABLE_DEMO_USERS=true .venv/bin/python -m scripts.seed_demo_users

.venv/bin/uvicorn queuemind.api.main:app --host 127.0.0.1 --port 8000 --reload
```

Verify backend health & readiness:

```bash
curl -fsS http://127.0.0.1:8000/ready
```

### 2. Vercel Eve Agent Runtime (`Terminal 2`)

```bash
cd agent
npm ci
cp .env.example .env.local
```

Configure `agent/.env.local` for either mode:

- **Offline / deterministic mock mode (no API key needed):**
  ```env
  QUEUEMIND_USE_MOCK_MODEL=1
  QUEUEMIND_AUTH_SECRET=<same-secret-as-root-.env>
  ```
- **Live OpenRouter mode:**
  ```env
  QUEUEMIND_LLM_PROVIDER=openrouter
  QUEUEMIND_AGENT_MODEL=meta/muse-ember-1.1:free
  QUEUEMIND_MODEL_CONTEXT_WINDOW=1048576
  OPENROUTER_API_KEY=<your-openrouter-api-key>
  QUEUEMIND_AUTH_SECRET=<same-secret-as-root-.env>
  ```

Build and start Eve on port `4274`:

```bash
npx eve build --skip-sandbox-prewarm
PORT=4274 npm run start
```

### 3. Next.js Operator Dashboard (`Terminal 3`)

```bash
cd web
npm ci
cp .env.example .env.local
npm run dev
```

Open **[http://localhost:3000/login](http://localhost:3000/login)** and sign in with any account from [Hackathon Demo Login](#hackathon-demo-login) (e.g., `demo-admin` or `demo-agent` / `QueueMindDemo2026!`, tenant `default`).

### Containerized Stack (Docker Compose / Podman)

```bash
cp .env.example .env
# Edit .env: set POSTGRES_PASSWORD and QUEUEMIND_AUTH_SECRET (>= 32 chars)
docker compose up -d --build
docker compose exec backend python -m scripts.seed
docker compose exec -e QUEUEMIND_ENABLE_DEMO_USERS=true backend python -m scripts.seed_demo_users
```

> See [Docker Deployment Guide](docs/deployment/docker.md) and [Podman Deployment Guide](docs/deployment/podman.md) for host-port overrides (`POSTGRES_HOST_PORT=5433`), OverlayFS notes, and runtime validation disclosures.

---

## Example Customer Scenarios

These examples come directly from the deterministic complaint fixture set ([scripts/seed.py](scripts/seed.py)) and illustrate how QueueMind separates verified evidence from claims and unsafe AI behaviour.

### Example 1: Critical Product Safety Hazard (`CASE-0003`)

- **Channel & Sender:** Website Chat — Lakshmi R. (`identity_verified: false` until verified)
- **Customer Message:**
  > *"geyser making sparking sound and burning smell, is it safe to use?? have small kids at home"*
- **QueueMind Behaviour:**
  1. **Deterministic Priority (`P0_CRITICAL`, `PRODUCT_SAFETY`):** Triggered by `sparking` and `burning smell` electrical/fire risk signals (not merely because `"small kids"` appears in text), forcing `requires_human_review = true`.
  2. **Evidence & Gaps Tracked:** Records `[order_reference, customer_contact_details, model_number]` as missing rather than guessing order records.
  3. **Safe Response Drafting (`response_drafting_specialist` + `validator.py`):** Instructs the customer **not to use or power on the unit** and routes to urgent safety inspection. Draft validator deterministically rejects any wording suggesting `"plug it back in"` or `"keep using"`.
  4. **Workflow Guardrail:** Closing a `P0_CRITICAL` case requires `support_manager`, `ops_lead`, or `admin` plus an explicit closure reason (`403` for `support_agent`).

### Example 2: Refund Discrepancy & Verification Boundary (`CASE-0004`)

- **Channel & Sender:** Email — Mohit Jain
- **Customer Message:**
  > *"Kindly refund ₹2,499 for the order cancelled on 3rd. It's been 10 days."*
- **Mock Source Record Metadata:** `refund_status = "processed_on_5th"`, `month_year_specified = false`, `independently_verified = false`
- **QueueMind Behaviour:**
  1. **Classification & Priority:** `REFUND` / `P3_NORMAL` with `refund_delay_claim` risk signal and missing `[order_reference, live_payment_gateway_verification]`.
  2. **Read-Only Record Verification (`verification_specialist`):** Reads `GET /cases/CASE-0004/verification/refund` and flags that only an internal mock indicator exists (`processed_on_5th` with ambiguous month/year), explicitly distinguishing **internal processed status** from **verified customer bank receipt**.
  3. **Draft Policy & HITL Protection:** Policy validator (`queuemind/responses/validator.py`) rejects any response draft falsely claiming *"funds reached your bank account"*, while any refund/cancellation execution proposal must pass Eve `request_action_approval`, separate-operator `APPROVED` review (`403` on self-approval), and idempotent mock execution (`real_side_effect = false`).

---

## Tech Stack

- **Backend:** Python `3.12+`, FastAPI `0.115+`, SQLAlchemy `2.0+`, Pydantic `2.x`, Alembic `1.13+`, `psycopg[binary]` `3.2+`, `uvicorn`
- **AI Agent Runtime:** Vercel Eve `1.11.0`, AI SDK `7.0+` (`ai`), `@openrouter/ai-sdk-provider` `3.1.0`, Zod `4.6+`, TypeScript
- **Operator Dashboard:** Next.js `16.4+` (App Router, `eve/react`), React `19.3+`, Tailwind CSS `4.1+`, Vitest `4.0+` + `jsdom`
- **Databases & Tooling:** PostgreSQL `16` (production / Compose / CI), SQLite (local dev & unit suites), Ruff, Pytest

---

## Security & Honest Limitations

- **Server-Enforced Auth, RBAC & Isolation:** Salted PBKDF2-HMAC-SHA256 (`600,000` iterations), HS256 JWTs (`iss="queuemind-api"`, `aud="queuemind"`), BFF `HttpOnly` cookies (`qm_session`), double-submit CSRF (`Origin` + `X-CSRF-Token`), in-memory Eve `verifiedTokenVault` (raw JWTs never enter LLM context or logs), tenant-scoped queries (`404` + audit log on cross-tenant access), and SHA-256 hash-chained `audit_logs`.
- **Non-Executing External Adapters:** Payment refunds, order cancellations, social replies, and outbound draft delivery run exclusively through simulated mock adapters (`real_side_effect = false`, `is_simulated = true`). No real customer refunds, cancellations, or outbound messages are sent.
- **Channel Integration Prerequisites:** Website Chat works out of the box locally; Email, Meta Instagram, and X webhooks fail closed (`503`) until provider secrets and tenant routing maps are supplied in `.env` ([Multi-Channel Intake Guide](docs/reference/multichannel-intake.md)).
- **Scope Disclosures:** See [Known Limitations](docs/reference/limitations.md) for details on process-local rate limiting/metrics/token vault constraints, database-role audit immutability hardening, and Docker vs. Podman validation scope.

---

## Testing & Submission Packaging

```bash
# Python linter & tests
.venv/bin/ruff check .
.venv/bin/pytest -q --ignore=tests/integration/test_live_stack_e2e.py --ignore=tests/database/test_postgres_persistence.py

# Deterministic intelligence benchmark
.venv/bin/python -m scripts.run_benchmark

# Eve Agent typecheck, Node tests, build & offline mock evals
cd agent
npm run typecheck
EVE_TELEMETRY_DISABLED=1 npm test
npx eve build --skip-sandbox-prewarm
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --exclude-tag live
cd ..

# Next.js Dashboard typecheck, lint, Vitest tests & production build
cd web
npm run typecheck && npm run lint && npm test && npm run build
cd ..

# Create a clean source submission archive (excludes .git, .venv, node_modules, .env*, *.db, build artifacts)
./scripts/package_submission.sh
```

---

## Documentation Index

- **Architecture:** [Overview](docs/architecture/overview.md) · [Backend](docs/architecture/backend.md) · [Eve Agent Runtime](docs/architecture/agent-runtime.md) · [Dashboard & BFF](docs/architecture/dashboard.md) · [Data Model](docs/architecture/data-model.md) · [Security](docs/architecture/security.md) · [Request Lifecycle](docs/architecture/request-lifecycle.md)
- **Setup & Deployment:** [Local Development](docs/development/local-development.md) · [Configuration](docs/deployment/configuration.md) · [Database & Migrations](docs/deployment/database.md) · [Docker Compose](docs/deployment/docker.md) · [Podman](docs/deployment/podman.md) · [Operations Runbook](docs/deployment/operations.md)
- **Reference & Quality:** [API Reference](docs/reference/api.md) · [Environment Variables](docs/reference/environment-variables.md) · [Multi-Channel Intake](docs/reference/multichannel-intake.md) · [Troubleshooting](docs/reference/troubleshooting.md) · [Known Limitations](docs/reference/limitations.md) · [Testing Guide](docs/development/testing.md) · [Evaluation Report](docs/development/evaluation.md)
- **Component Guides & Policies:** [agent/README.md](agent/README.md) · [web/README.md](web/README.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md)
