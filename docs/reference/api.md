# API & Proxy Endpoints Reference

All operational routes were verified directly from [queuemind/api/main.py](../../queuemind/api/main.py), [agent/agent/channels/eve.ts](../../agent/agent/channels/eve.ts), and [web/src/lib/proxy-allowlist.ts](../../web/src/lib/proxy-allowlist.ts).

## 1. FastAPI Backend (`:8000`)

OpenAPI documentation is available locally at `/docs`, `/redoc`, and `/openapi.json` (blocked from browser exposure through the Next.js BFF).

| Method | Path | Auth / Role | Purpose |
| --- | --- | --- | --- |
| `GET` | `/health` | Unauthenticated | Liveness probe (`SELECT 1`). |
| `GET` | `/ready` | Unauthenticated | Readiness probe checking `validate_production_settings()`, DB connectivity, and all 11 required schema tables. |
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
| `GET` | `/approvals` | Authenticated | Tenant-scoped approvals list with optional `status`, `limit`, `offset` and linked case/execution summary. |
| `POST` | `/cases/{case_id}/approvals` | Authenticated | Create a `PENDING` approval proposal (`Idempotency-Key` supported). |
| `GET` | `/cases/{case_id}/approvals` | Authenticated | List approvals for a case. |
| `POST` | `/approvals/{approval_id}/decision` | `support_manager`, `ops_lead`, `admin` | Record `APPROVED` or `REJECTED` (blocks self-approval `403`, duplicate `409`, expired `410`). |
| `POST` | `/approvals/{approval_id}/execute` | `support_manager`, `ops_lead`, `admin` | Execute approved non-executing mock adapter (`Idempotency-Key` required, `409` if not `APPROVED`). |
| `GET` | `/cases/{case_id}/executions` | Authenticated | List external adapter execution logs for a case. |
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
