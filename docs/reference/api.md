# API & Proxy Endpoints Reference

All operational routes were verified directly from [queuemind/api/main.py](../../queuemind/api/main.py), [agent/agent/channels/eve.ts](../../agent/agent/channels/eve.ts), and [web/src/lib/proxy-allowlist.ts](../../web/src/lib/proxy-allowlist.ts).

## 1. FastAPI Backend (`:8000`)

OpenAPI documentation is available locally at `/docs`, `/redoc`, and `/openapi.json` (blocked from browser exposure through the Next.js BFF).

| Method | Path | Auth / Role | Purpose |
| --- | --- | --- | --- |
| `GET` | `/health` | Unauthenticated | Liveness probe (`SELECT 1`). |
| `GET` | `/ready` | Unauthenticated | Readiness probe checking `validate_production_settings()`, DB connectivity, and all 14 required schema tables. |
| `GET` | `/metrics` | `ops_lead`, `admin` | Tenant-scoped latency percentiles (`p50`/`p95`/`max`), request/error counts, and queue metrics. |
| `POST` | `/auth/token` | Unauthenticated (rate-limited) | Verify username/password (`tenant_slug` defaults to `default`) and issue HS256 JWT. |
| `GET` | `/auth/me` | Authenticated | Return current verified `PrincipalResponse`. |
| `GET` | `/users` | `support_manager`, `ops_lead`, `admin` | List safe tenant operator records (`UserRead`; excludes password hashes). |
| `POST` | `/users` | `admin` | Provision a new tenant-scoped operator (`201`, `409` on duplicate username). |
| `GET` | `/queue` | Authenticated | Priority-ordered complaint queue (`P0`–`P4`) with optional `priority`, `status`, `category`, `search` filters. |
| `GET` | `/analytics/summary` | Authenticated | Tenant queue counts by priority, category, status, human-review count, and pending approvals. |
| `GET` | `/cases` | Authenticated | List tenant cases with optional `priority`, `status`, `category`, `assigned_team` filters. |
| `GET` | `/cases/{case_id}` | Authenticated | Case overview, customer, identities, messages, assessments, and approvals (accepts UUID or `case_reference`). |
| `GET` | `/cases/{case_id}/messages` | Authenticated | Chronological complaint messages for a case. |
| `POST` | `/cases/{case_id}/assess` | Authenticated | Run deterministic intelligence assessment (`assess_case`) and persist `RiskAssessment`. |
| `GET` | `/cases/{case_id}/assessments` | Authenticated | Assessment history for a case. |
| `GET` | `/cases/{case_id}/audit` | Authenticated | Chronological case audit timeline (`sequence_number ASC`). |
| `POST` | `/cases/{case_id}/assign` | `support_manager`, `ops_lead`, `admin` | Assign `SupportTeam` and/or active tenant `User` (`409` if `CLOSED`). |
| `POST` | `/cases/{case_id}/status` | Authenticated (`support_manager`+ for P0/P1/`ESCALATED` close) | Validated workflow status transition with optional `expected_status` optimistic lock. |
| `GET` | `/cases/{case_id}/verification/{order\|refund\|installation\|service-history}` | Authenticated | Read-only backend record verification against customer claims. |
| `GET` | `/cases/{case_id}/drafts` | Authenticated | List persisted evidence-grounded response drafts and delivery attempts for a case. |
| `GET` | `/cases/{case_id}/drafts/{draft_id}` | Authenticated | Fetch a specific draft version and its policy report. |
| `POST` | `/cases/{case_id}/drafts/validate` | Authenticated | Deterministically validate a proposed draft without persisting it. |
| `POST` | `/cases/{case_id}/drafts` | Authenticated | Persist a validated response draft (never auto-approves or delivers). |
| `POST` | `/cases/{case_id}/drafts/{draft_id}/edit` | Authenticated | Record operator revision of a draft (re-runs policy validator). |
| `POST` | `/cases/{case_id}/drafts/{draft_id}/submit-approval` | Authenticated | Link or create a `PENDING` approval for a response draft/resolution proposal. |
| `POST` | `/cases/{case_id}/drafts/{draft_id}/decision` | `support_manager`, `ops_lead`, `admin` | Approve or reject a response draft (blocks self-approval `403`, policy violations `409`). |
| `POST` | `/cases/{case_id}/drafts/{draft_id}/deliver` | `support_manager`, `ops_lead`, `admin` | Dispatch an approved draft via the simulated mock channel adapter (`Idempotency-Key` supported). |
| `GET` | `/approvals` | Authenticated | Tenant-scoped approvals list with optional `status`, `limit`, `offset` and linked case/execution summary. |
| `POST` | `/cases/{case_id}/approvals` | Authenticated | Create a `PENDING` approval proposal (`Idempotency-Key` supported). |
| `GET` | `/cases/{case_id}/approvals` | Authenticated | List approvals for a case. |
| `POST` | `/approvals/{approval_id}/decision` | `support_manager`, `ops_lead`, `admin` | Record `APPROVED` or `REJECTED` (blocks self-approval `403`, duplicate `409`, expired `410`). |
| `POST` | `/approvals/{approval_id}/execute` | `support_manager`, `ops_lead`, `admin` | Execute approved non-executing mock adapter (`Idempotency-Key` required, `409` if not `APPROVED`). |
| `GET` | `/cases/{case_id}/executions` | Authenticated | List external adapter execution logs for a case. |
| `GET` | `/intake/channels` | Authenticated | Report non-secret configuration status of intake channels (`website_chat`, `email`, `instagram`, `x`). |
| `POST` | `/intake/webchat/session` | Unauthenticated or Operator JWT | Issue signed web chat conversation token (`X-WebChat-Token` or authenticated session). |
| `POST` | `/intake/webchat/messages` | `X-WebChat-Token` or JWT | Submit a web chat complaint into `ingest_complaint_message()`. |
| `POST` | `/intake/webhooks/email` | `X-QueueMind-Signature` | Ingest signed inbound email webhook JSON payload. |
| `GET` / `POST` | `/intake/webhooks/instagram` | Meta `hub.verify_token` / `X-Hub-Signature-256` | Instagram webhook challenge verification and signed event ingestion. |
| `GET` / `POST` | `/intake/webhooks/x` | X `crc_token` / `X-Twitter-Webhooks-Signature` | X Account Activity CRC challenge and signed event ingestion. |
| `GET` | `/audit/logs` | `ops_lead`, `admin` | Paginated tenant audit explorer (`action`, `case_id` UUID, `actor_id`, `limit`, `offset`). |
| `GET` | `/audit/verify` | `ops_lead`, `admin` | Verify tenant audit hash chain (`valid`, `checked_count`, `errors`). |

## 2. Eve Channel Endpoints (`:4274`, Mounted via `eveChannel`)

- `GET` / `HEAD` `/eve/v1/health` — Eve server readiness (`{"ok":true,"status":"ready",...}`).
- `GET` `/eve/v1/info` — Channel/agent metadata.
- `POST` `/eve/v1/session` — Start a new agent session (`Authorization: Bearer <jwt>`).
- `POST` `/eve/v1/session/{id}` — Submit follow-up message or HITL `answers`.
- `POST` `/eve/v1/session/{id}/{cancel|compact|clear|end|reset}` — Session lifecycle controls.
- `GET` `/eve/v1/session/{id}/stream` — NDJSON streaming session events.
- `GET` `/eve/v1/session/{id}/descendants/stream` — Subagent event stream.
- `GET` `/eve/v1/session/{id}/subagents/{subagent}/{child}/stream` — Specific subagent stream.

## 3. Next.js BFF Routes (`:3000`)

- `POST /api/auth/login` -> FastAPI `POST /auth/token` (sets `HttpOnly` `qm_session` and `qm_csrf`)
- `GET /api/auth/me` -> FastAPI `GET /auth/me`
- `POST /api/auth/logout` -> clears `qm_session` and `qm_csrf` (CSRF-checked)
- `/api/backend/[...path]` -> Allowlisted FastAPI routes above (excludes `/auth/token`, `/metrics`, `/docs`, `/openapi.json`)
- `/api/eve/[...path]` -> Allowlisted `/eve/v1/*` routes above (excludes `/eve/v1/dev/*`)
