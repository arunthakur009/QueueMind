# QueueMind AI — Phase 4 Implementation Plan

**Branch:** `feat/phase-4-production-hardening` (branched from `main` @ `36e636b`)  
**Date:** 2026-12-13  

---

## 1. Current Architecture & Phase 3 Baseline

- **Agent Runtime (`agent/`):** Vercel Eve `1.11.0`, AI SDK `7.1.4`, `@openrouter/ai-sdk-provider` `3.1.0`, Node.js `v24.24.0`. Uses `defineDynamic` (`durability: "live"`) supporting `openrouter`, `gateway`, and offline `mockModel`, with 7 typed tools (`defineTool` + Zod), 2 specialist subagents (`safety_risk_specialist`, `case_investigation_specialist`), and HITL `always()` approval gating on `request_action_approval`.
- **Backend (`queuemind/`):** Python `3.12.3`, FastAPI, SQLAlchemy `2.x`, Pydantic `v2`, Alembic (`d8c4f10ab7a3_initial_schema`), SQLite default. Deterministic intelligence engine (`queuemind/intelligence/`) with P0/P1 overrides, weighted scoring, and 32-scenario synthetic benchmark.
- **Verified Phase 3 Baseline on `feat/phase-4-production-hardening`:**
  - `.venv/bin/pytest`: **53 passed**
  - `.venv/bin/ruff check .`: **0 errors**
  - `npm run typecheck` (`tsc`): **0 errors**
  - `npm test` (`agent/tests/model.test.ts`): **8/8 passed**
  - `npx eve build --skip-sandbox-prewarm`: **Succeeded**
  - `npx eve eval --exclude-tag live`: **5/5 suites, 43/43 gates passed**
- **Local Infrastructure Audit:**
  - PostgreSQL `16.15` binaries (`/usr/lib/postgresql/16/bin/initdb`, `pg_ctl`, `psql`) are available locally for real PostgreSQL migration and integration testing.
  - `docker` / `docker compose` CLI is **not installed** in this environment; Dockerfiles and Compose manifests will be authored and validated statically, with live container builds flagged as unexecuted on this host.

---

## 2. Identified Production Gaps & Risks

1. **Database & Multi-Tenancy:** No PostgreSQL driver (`psycopg`) installed yet, no PostgreSQL connection pooling settings, missing indexes on `cases.category`, `cases.created_at`, `audit_logs.action`, `audit_logs.created_at`, and no `Tenant` isolation across tables.
2. **Authentication & Authorization:** FastAPI routes currently have no token authentication or server-side RBAC; `reviewer_role` was previously accepted from request payloads without verifying caller identity; no rate limiting, CORS restriction, or request-size guard exists.
3. **Reliability:** No `X-Correlation-ID` / structured JSON logging, no `/ready` dependency probe, no server-side `Idempotency-Key` deduplication on writes, and no bounded retry/backoff policy in `agent/agent/lib/backend.ts`.
4. **Audit Integrity:** `AuditLog` currently lacks sequence numbers, tamper-evident hash chaining (`prev_hash` / `record_hash`), mutation guards, and a CLI verification command.
5. **Intelligence Regressions:** Phase 3 benchmark identified 3 documented misses (`SYNTH-0032` missed `"delivery is 1 day late"`, `SYNTH-0016` false-positive `"dispatch"`, `SYNTH-0017` false-positive `"never arrived"` on a refund).
6. **Latency & External Boundaries:** Root agent sometimes issues redundant tool calls or heavy subagent delegations; no typed adapter interfaces exist for payment/order/social execution boundaries.

---

## 3. Proposed Changes & Execution Sequence

1. **Section 1 & 3 (Database, PostgreSQL & Multi-Tenancy):**
   - Install `psycopg[binary]`, support `DATABASE_URL` + `QUEUEMIND_DATABASE_URL`, add PostgreSQL connection pooling and environment validation (`development` / `test` / `production`).
   - Add `tenants`, `users`, `external_action_executions` tables; add `tenant_id` across `customers`, `customer_identities`, `complaint_messages`, `cases`, `risk_assessments`, `approvals`, `audit_logs`; add missing indexes and tamper-evident audit columns via non-destructive Alembic migration (`add_phase4_hardening`).
   - Verify migrations, concurrency, rollbacks, and cross-tenant isolation against both SQLite and a real PostgreSQL 16 cluster.
2. **Section 2 (API Security & Authorization):**
   - Implement PBKDF2-HMAC-SHA256 user credentials and HMAC-SHA256 signed bearer tokens with `exp`, `sub`, `tenant_id`, and `role` (`support_agent`, `support_manager`, `ops_lead`, `admin`).
   - Enforce server-side RBAC, self-approval prevention, sliding-window rate limiting (`429`), request size limits (`413`), explicit CORS origins, and secret-free error responses.
   - Update Eve backend client (`agent/agent/lib/backend.ts`) to authenticate with a `support_agent` service token/login so Eve cannot self-approve.
3. **Section 4 (API & Eve Reliability):**
   - Add correlation IDs, structured JSON logging with secret redaction, `/ready` DB probe, `Idempotency-Key` deduplication, and bounded GET/idempotent retries with jitter in `agent/agent/lib/backend.ts`.
4. **Section 5 (Audit Integrity):**
   - Implement hash-chained `AuditLog` entries (`prev_hash`, `record_hash`, `sequence_number`), SQLAlchemy mutation/delete blocks, and `python -m scripts.verify_audit` CLI + unit/tamper tests.
5. **Section 6 (Intelligence Engine Improvements):**
   - Fix `SYNTH-0032`, `SYNTH-0016`, `SYNTH-0017` in `queuemind/intelligence/rules.py` while keeping the 39 original benchmark labels intact and adding Phase 4 regression cases.
6. **Section 7 & 8 (Latency Optimization, Observability & Deployment):**
   - Instrument request/DB/tool/agent latency, add `/metrics`, refine `agent/agent/instructions.md` for conditional specialist delegation and minimal duplicate tool calls, add `Dockerfile`, `agent/Dockerfile`, `docker-compose.yml`, and `.env.example` updates.
7. **Section 9, 10 & 11 (External Action Adapters, Full Regression Suite & Documentation):**
   - Implement typed mock adapters (`queuemind/integrations/`) separating recommendation → approval → execution tracking, expand tests across all domains, and produce `docs/phase-4-security-model.md`, `docs/phase-4-deployment.md`, `docs/phase-4-evaluation.md`, and updated `README.md`.
