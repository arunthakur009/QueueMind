# QueueMind AI — Phase 5 Operator Dashboard Architecture

**Branch:** `feat/phase-5-operator-dashboard` (branched from `feat/phase-4-production-hardening` @ `9f36724`)  
**Status:** Stage 2 Complete (Eve Channel JWT Auth & Per-Operator Backend Context Propagation Implemented; Frontend Not Yet Started)

### Stage 1 Pre-Implementation Discrepancies & Resolutions

1. **`AuditLogRead` schema gap:** `queuemind/schemas/governance.py` omits `tenant_id`, `target_type`, `target_id`, `sequence_number`, `prev_hash`, and `record_hash`. Resolved by adding `AuditLogDetailRead` in `queuemind/schemas/api.py` without breaking `AuditLogRead`.
2. **`Approval` execution join gap:** `Approval` has no direct `.execution` ORM relationship (`ExternalActionExecution.approval_id` holds the FK). Resolved via tenant-scoped batch lookup in `GET /approvals`.
3. **Assignment team & agent validation:** Added `SupportTeam` (`StrEnum` in `queuemind/enums.py`), tenant-scoped active `User` lookup (`404` on unknown/cross-tenant users, `400` on inactive), and restricted `POST /cases/{case_id}/assign` + `GET /users` strictly to `support_manager`, `ops_lead`, and `admin` (`403` for `support_agent`).
4. **Full `CaseStatus` transition graph:** Expanded transition map (`ALLOWED_CASE_STATUS_TRANSITIONS`) to cover existing enum states `NEW`, `AWAITING_APPROVAL`, and `ESCALATED` alongside `TRIAGED`, `ASSIGNED`, `IN_PROGRESS`, `AWAITING_CUSTOMER`, `RESOLVED`, and terminal `CLOSED`, plus optional `expected_status` optimistic locking.

---

## 1. Existing Repository & Frontend Architecture Audit

### 1.1 Existing Frontend Status

- **No frontend web application currently exists in the repository.** There are zero `.tsx`, `.jsx`, `.html`, `.css`, Next.js, or Vite files anywhere in the workspace.
- The existing TypeScript codebase under [agent/](file:///home/arunthakur/QueueMind/agent/package.json) is exclusively the **Vercel Eve `1.11.0`** agent runtime (`ai@7.0.172`, `@openrouter/ai-sdk-provider@3.1.0`, `zod@4.6.7`, `typescript@7.0.2`).
- Existing Eve server/channel surface in [agent/agent/channels/eve.ts](file:///home/arunthakur/QueueMind/agent/agent/channels/eve.ts) exposes the built-in `/eve/v1/*` HTTP API (`GET /eve/v1/health`, `GET /eve/v1/info`, `POST /eve/v1/session`, `POST /eve/v1/session/:sessionId`, `GET /eve/v1/session/:sessionId/stream`, `GET /eve/v1/session/:sessionId/descendants/stream`, turn control routes) currently guarded by `[vercelOidc(), localDev(), placeholderAuth()]`.

### 1.2 Existing Backend, Security & Agent Capabilities (Phases 1–4)

- **Python Backend ([queuemind/api/main.py](file:///home/arunthakur/QueueMind/queuemind/api/main.py)):** FastAPI `0.4.0` exposing tenant-isolated, RBAC-protected REST endpoints backed by SQLAlchemy 2.x (PostgreSQL 16 + local SQLite) and Alembic (`d8c4f10ab7a3` + `52256634f0c9`).
- **Deterministic Intelligence Engine ([queuemind/intelligence/](file:///home/arunthakur/QueueMind/queuemind/intelligence/__init__.py)):** Pure Python classifier, risk detector, configurable weighted P0–P4 priority engine with hard P0 safety & P1 legal/fraud overrides, structured decision explainer, and `assess_case` persistence service.
- **Security & Multi-Tenancy ([queuemind/security/](file:///home/arunthakur/QueueMind/queuemind/security/__init__.py)):** PBKDF2-HMAC-SHA256 passwords (`600,000` iterations), stateless HS256 JWT bearer tokens ([tokens.py](file:///home/arunthakur/QueueMind/queuemind/security/tokens.py)), server-side `UserRole` RBAC (`support_agent`, `support_manager`, `ops_lead`, `admin`), anti-self-approval + atomic conditional SQL approval updates, strict `tenant_id` scoping (`404` + `CROSS_TENANT_ACCESS_BLOCKED` on IDOR), sliding-window rate limits (`429`), request size cap (`413`), and explicit CORS (`QUEUEMIND_CORS_ORIGINS`).
- **Tamper-Evident Audit & Safe Execution Boundaries:** SHA-256 hash-chained `AuditLog` ([ledger.py](file:///home/arunthakur/QueueMind/queuemind/audit/ledger.py)) and non-executing mock external adapters ([integrations/](file:///home/arunthakur/QueueMind/queuemind/integrations/__init__.py)) gated behind `ApprovalStatus.APPROVED` + `Idempotency-Key` (`real_side_effect=False`).
- **Eve Tools ([agent/agent/tools/](file:///home/arunthakur/QueueMind/agent/agent/tools)):** `list_cases`, `get_case_details`, `get_case_history`, `assess_case`, `get_priority_queue`, `get_queue_summary`, `request_action_approval` (`approval: always()`), plus `safety_risk_specialist` and `case_investigation_specialist` subagents.

---

## 2. Proposed Frontend Architecture

### 2.1 Framework, Styling & Integration Choice

- **Workspace Path:** `web/` (Next.js App Router, TypeScript, Tailwind CSS)
- **Why Next.js App Router + `eve/react` (`useEveAgent`)?**
  1. **Native Eve 1.11.0 Compatibility:** Installed `eve@1.11.0` provides first-party React hooks (`useEveAgent` from `eve/react`) supporting streaming session NDJSON events, subagent descendant tracking (`followAgents: true`), and HITL tool approval/question interactive cards without building a custom agent runtime or duplicating Eve state machines.
  2. **Secure Same-Origin BFF Boundary:** Next.js Server Route Handlers (`/api/auth/*`, `/api/backend/[...path]`, `/api/eve/[...path]`) keep `httpOnly` auth session cookies opaque to browser JavaScript, inject server-side `Authorization: Bearer <jwt>` headers to FastAPI and Eve, forward `X-Correlation-ID` & `Idempotency-Key`, and avoid exposing internal container URLs (`http://backend:8000`, `http://agent:3000`) directly to browsers.
  3. **Topology Portability:** Works identically across local dev (`uvicorn` + `eve dev` + `next dev`), Phase 4 `docker-compose.yml` (adding a `web` service), and Vercel services (`vercel.ts` + `withEve`).
  4. **Styling & Accessibility:** Tailwind CSS with a structured high-signal operations design system (high-contrast priority badges `P0_CRITICAL`..`P4_LOW`, explicit mock-boundary warning banners, fixed tabular columns for dense queues, monospace IDs/audit hashes).

### 2.2 Non-Negotiable Architecture Boundaries

- **Zero Client Business Logic:** The frontend renders backend assessments, scores, risk types, and overrides verbatim—it never recomputes categories, priorities, or approval eligibility in TypeScript. Client-side UI hiding of manager actions is UX convenience only; FastAPI enforces all permissions server-side.
- **Explicit Mock-Execution Disclosure:** Every approval execution control and execution log banner explicitly indicates `"Mock Adapter — No Live Payment, Order, or Social Action Executed"` (`real_side_effect === false`).
- **Unmodified Agent Scope:** No new Eve subagents, agent tools, LangChain/LangGraph runtimes, or customer complaint submission forms are added.

---

## 3. Route Structure (`web/src/app/`)

| Route | Access | Purpose |
|---|---|---|
| `/login` | Public | Operator sign-in (`POST /api/auth/login` -> FastAPI `POST /auth/token`), tenant slug selector (defaults to `default`). |
| `/` (Queue Workspace) | All authenticated roles | Prioritised complaint queue (`P0_CRITICAL` -> `P4_LOW`), priority/category/status filters, search, SLA/message counts, human-review flags, and top KPI strip. |
| `/cases/[caseRef]` | All authenticated roles | Full Case Investigation Workspace: chronological cross-channel timeline, `CustomerIdentity` verification status badges (`verified: false` highlighted), missing-information alerts, deterministic `RiskAssessment` score breakdown & evidence provenance, approval proposals, mock execution controls (role-gated), case audit log, and contextual **Eve Assistant Drawer** (`useEveAgent`). |
| `/approvals` | All authenticated roles (decide/execute gated to `support_manager`, `ops_lead`, `admin`) | Cross-case Pending & Historical Approvals Inbox with side-by-side proposed action JSON, anti-self-approval indicator, expiry countdown, Approve/Reject decision modal, and Mock Adapter Execute trigger. |
| `/assistant` | All authenticated roles | Dedicated full-screen Eve Operations Copilot powered by `useEveAgent` with case quick-context chips, live tool-call inspection cards, subagent trace collapsible cards, and interactive Eve HITL tool-approval prompts. |
| `/audit` | `ops_lead`, `admin` | Tamper-evident hash-chain verification trigger (`GET /audit/verify`), chain status banner, and filterable tenant `AuditLog` explorer (sequence numbers, actor, target, truncated hashes). |
| `/admin/users` | `admin` (`ops_lead` read-only if permitted) | Tenant user directory (`GET /users`), RBAC user provisioning (`POST /users`), and live `/metrics` + `/ready` operational telemetry card. |

---

## 4. Component Hierarchy

```text
AppShell (AuthGuard + TenantBadge + TopNav + HealthPill + RoleBadge)
├── PriorityBadge / StatusBadge / CategoryBadge / VerificationChip
├── MockBoundaryBanner (explicit non-live integration indicator)
├── QueuePage (/)
│   ├── SummaryKpiStrip (total cases, P0/P1 counts, human review required, pending approvals)
│   ├── QueueFilterBar (priority, status, category, text search, refresh)
│   └── PriorityQueueTable
│       └── QueueRow (case_reference, customer + verification chip, P0-P4 pill, missing info count, actions)
├── CaseDetailPage (/cases/[caseRef])
│   ├── CaseHeaderBar (title, priority/category, workflow status control, assignee control, "Run Assessment" button)
│   ├── MissingInfoBanner (highlights missing order_reference / product_model / attachment_text)
│   ├── Two-Column Workspace
│   │   ├── Left: MessageTimeline (chronological PRIMARY / FOLLOW_UP / CROSS_CHANNEL cards; preserves raw_text)
│   │   └── Right Tabs:
│   │       ├── AssessmentTab (override badge, 5-factor ScoreBreakdown bars, sourced evidence table, assessment history)
│   │       ├── ApprovalsAndExecutionsTab (propose approval form, decision modal, idempotent mock execute button + execution receipts)
│   │       └── CaseAuditTab (per-case hash-chained audit timeline)
│   └── EveCaseCopilotDrawer (`useEveAgent`, pre-populated case prompt chips, HITL tool approval card)
├── ApprovalsInboxPage (/approvals)
│   ├── ApprovalStatusTabs (PENDING / APPROVED / REJECTED / CANCELLED)
│   └── ApprovalCardList
│       └── ApprovalDecisionModal (comment + approve/reject + self-approval/role guard feedback)
├── AuditIntegrityPage (/audit)
│   ├── AuditVerificationCard (Verify Hash Chain CTA, checked_count, error list if tampered)
│   └── AuditLogTable (sequence #, timestamp, actor, action, case ref, hash chain preview)
└── AdminAndObservabilityPage (/admin/users)
    ├── SystemTelemetryPanel (/ready checks, /metrics p50/p95/max latencies, queue_size, agent errors)
    └── UserProvisioningPanel (tenant user list + create user form)
```

---

## 5. API Integration Map

### 5.1 Supported by Existing Phase 4 Backend

| Dashboard Feature | Backend Endpoint | Notes / Contract |
|---|---|---|
| Operator Login / Logout / Me | `POST /auth/token`, `GET /auth/me` | Validates username/password, binds `tenant_id` + `role` |
| Queue Overview KPIs | `GET /analytics/summary` | Returns `QueueSummaryResponse` |
| Priority Queue Table | `GET /queue` | Sorted `P0`->`P4`; returns `list[QueueItemResponse]` |
| Case Filtered List | `GET /cases` | Supports `priority`, `status`, `category`, `assigned_team` |
| Case Investigation Detail | `GET /cases/{id}` & `/messages` & `/assessments` | Returns customer + identities, chronological messages, assessments, approvals |
| Re-run Intelligence Assessment | `POST /cases/{id}/assess` | Re-runs deterministic engine idempotently and returns `AssessCaseResponse` |
| Propose Approval Request | `POST /cases/{id}/approvals` | Uses `Idempotency-Key` header, returns `ApprovalRead` (`PENDING`) |
| Human Approval / Rejection | `POST /approvals/{id}/decision` | Enforces manager/ops/admin role + blocks self-approval (`403`) + atomic `409` / `410` |
| Mock Adapter Execution & Logs | `POST /approvals/{id}/execute`, `GET /cases/{id}/executions` | Requires `Idempotency-Key` + `APPROVED` status; returns `ExternalActionExecutionRead` (`real_side_effect=false`) |
| Audit Integrity Verification | `GET /audit/verify` | `ops_lead` / `admin`; returns `AuditVerificationResponse` |
| System Health & Telemetry | `GET /health`, `GET /ready`, `GET /metrics` | Readiness checks + p50/p95/max latencies + live priority counts |
| User Provisioning | `POST /users` | `admin`-only inside caller's `tenant_id` |
| Streaming Agent Copilot | `/eve/v1/session`, `/eve/v1/session/:id`, `/eve/v1/session/:id/stream` | Consumed via `useEveAgent` |

### 5.2 Missing Backend Endpoints & Proposed Contracts

The following gaps were identified in [queuemind/api/main.py](file:///home/arunthakur/QueueMind/queuemind/api/main.py) and [queuemind/schemas/api.py](file:///home/arunthakur/QueueMind/queuemind/schemas/api.py):

1. **`GET /approvals`** *(Tenant-Wide Approvals Inbox)*
   - **Why needed:** Currently approvals are only listable per case (`/cases/{id}/approvals`).
   - **Query params:** `status: ApprovalStatus | None`, `limit: int = 50` (1..200), `offset: int = 0`.
   - **Auth:** `CurrentPrincipal` (tenant-scoped).
   - **Response (`list[ApprovalQueueItem]`):**
     ```json
     [
       {
         "approval": { "id": "uuid", "case_id": "uuid", "action_type": "REFUND_EXECUTION", "proposed_action": {}, "status": "PENDING", "requested_by": "...", "reviewed_by": null, "reviewer_comment": null, "created_at": "...", "reviewed_at": null },
         "case_reference": "CASE-0004",
         "case_title": "...",
         "case_priority": "P3_NORMAL",
         "case_category": "REFUND",
         "execution": null
       }
     ]
     ```

2. **`GET /cases/{case_id}/audit` & `GET /audit/logs`** *(Audit Trail Explorer)*
   - **Why needed:** `/audit/verify` returns pass/fail only; operators need to inspect case audit timelines and security/admin logs.
   - **Auth:** `GET /cases/{id}/audit` -> `CurrentPrincipal` (tenant-scoped); `GET /audit/logs` -> `OpsOrAdminPrincipal` (`ops_lead`, `admin`).
   - **Response schema (`AuditLogDetailRead`):** extends `AuditLogRead` with `target_type: str | None`, `target_id: str | None`, `sequence_number: int | None`, `prev_hash: str | None`, `record_hash: str | None`.
   - **`GET /audit/logs` query params:** `action: str | None`, `case_id: UUID | None`, `actor_id: str | None`, `limit: int = 50`, `offset: int = 0` returning `AuditLogListResponse(items, total, limit, offset)`.

3. **`POST /cases/{case_id}/assign` & `POST /cases/{case_id}/status`** *(Controlled Triage Actions)*
   - **Why needed:** Operators need to assign teams/agents and advance workflow status (`TRIAGED`, `ASSIGNED`, `IN_PROGRESS`, `AWAITING_CUSTOMER`, `RESOLVED`, `CLOSED`) safely without bypassing deterministic priority or audit trails.
   - **Request/Response:**
     - `POST /cases/{case_id}/assign` (`CaseAssignRequest`: `assigned_team: str | None`, `assigned_agent: str | None`) -> `CaseRead` (records `CASE_ASSIGNED` in `AuditLog`).
     - `POST /cases/{case_id}/status` (`CaseStatusUpdateRequest`: `status: CaseStatus`, `reason: str | None = None`) -> `CaseRead`.
   - **Guardrails:** `support_agent` can update routine statuses (`TRIAGED`, `ASSIGNED`, `IN_PROGRESS`, `AWAITING_CUSTOMER`); resolving/closing `P0_CRITICAL` or `P1_HIGH` cases requires `support_manager` / `ops_lead` / `admin` (`403` otherwise); `resolved_at` automatically managed on `RESOLVED`/`CLOSED`; priority cannot be modified via these routes. Records `CASE_STATUS_UPDATED` in `AuditLog`.

4. **`GET /users`** *(Tenant Operator Directory)*
   - **Why needed:** Admin console user list and assignee picker.
   - **Auth:** `require_roles(UserRole.SUPPORT_MANAGER, UserRole.OPS_LEAD, UserRole.ADMIN)` (strictly scoped to `principal.tenant_id`, returning `list[UserRead]` with no `password_hash`).

5. **Optional Query Filters on `GET /queue`**
   - **Why needed:** Allow server-side filtering (`priority`, `status`, `category`, `search`) without breaking existing callers that invoke `GET /queue` with zero params.

---

## 6. Authentication and Authorization Flow

```text
Browser (Next.js App)
   │ 1. POST /api/auth/login { username, password, tenant_slug }
   ▼
Next.js BFF Route Handler (Server)
   │ 2. POST {QUEUEMIND_API_URL}/auth/token
   ▼
FastAPI Backend
   │ 3. Verify PBKDF2 hash -> issue HS256 JWT (user_id, tenant_id, username, role, exp)
   │ 4. BFF sets HttpOnly, SameSite=Lax cookie (`qm_session` holding signed JWT)
   │    & returns PrincipalResponse (never exposes raw JWT to localStorage)
   │
   ├── Subsequent API calls (/api/backend/*):
   │     BFF reads HttpOnly cookie -> attaches `Authorization: Bearer <jwt>` + `X-Correlation-ID`
   │     -> FastAPI verifies JWT, active User/Tenant, RBAC role, & tenant isolation.
   │     If FastAPI returns 401 -> BFF clears cookie & UI redirects to /login.
   │
   └── Streaming Eve Copilot calls (/api/eve/v1/*):
         Option A (recommended for Phase 5): Next.js BFF route checks `qm_session` cookie
         via FastAPI `GET /auth/me`, forwards request to `{QUEUEMIND_EVE_URL}/eve/v1/*` with
         verified `forwardedPrincipal` / HMAC verifier header, AND `agent/channels/eve.ts`
         replaces `placeholderAuth()` with a custom HS256 verifier (`verifyJwtHmac` / `localDev()`
         restricted to dev) trusting tokens signed by `QUEUEMIND_AUTH_SECRET`!
         Meanwhile, Eve tools continue authenticating to FastAPI using `QUEUEMIND_BACKEND_USERNAME`
         or forwarded user context so tool calls respect backend RBAC & tenant scope.
```

> **Important Eve Tenant & RBAC Alignment:** Note that in multi-tenant production, Eve's outbound backend token (`agent/agent/lib/backend.ts`) should match the authenticated operator's tenant and role (via per-request bearer/forwarded credential) rather than a single static service account across tenants. Staging Option A's BFF/token forwarding preserves tenant boundaries end-to-end.

---

## 7. Required Backend Changes Summary

1. Add `GET /approvals` + `ApprovalQueueItem` schema.
2. Add `GET /cases/{case_id}/audit`, `GET /audit/logs`, and `AuditLogDetailRead` / `AuditLogListResponse` schemas.
3. Add `POST /cases/{case_id}/assign` (`CaseAssignRequest`) and `POST /cases/{case_id}/status` (`CaseStatusUpdateRequest`) with RBAC checks on high-severity closure and hash-chained `AuditLog` events.
4. Add `GET /users` (`support_manager` / `ops_lead` / `admin`, tenant-scoped).
5. Add optional `priority`, `status`, `category`, `search` filters to `GET /queue`.
6. Update `create_access_token` ([tokens.py](file:///home/arunthakur/QueueMind/queuemind/security/tokens.py)) to include optional standard `iss="queuemind-api"` and `aud="queuemind"` claims (preserving backward compatibility in `decode_access_token`) so `agent/channels/eve.ts` can verify the exact same JWT via `verifyJwtHmac` alongside `localDev()`.
7. Update `QUEUEMIND_CORS_ORIGINS` defaults/docs if local Next.js runs on `http://localhost:3000` (already default!) or Docker Compose adds `web` service on port `3000`.

---

## 8. Testing Strategy

1. **Backend Pytest Extensions (`tests/`):**
   - `GET /approvals`, `GET /cases/{id}/audit`, `GET /audit/logs`, `POST /cases/{id}/assign`, `POST /cases/{id}/status`, `GET /users`, and filtered `GET /queue`.
   - Enforce RBAC (`support_agent` cannot close `P0_CRITICAL` cases, access `GET /audit/logs`, or call `GET /users` / `POST /users`).
   - Cross-tenant IDOR checks for all new endpoints (`404` + `CROSS_TENANT_ACCESS_BLOCKED`).
2. **Eve Channel Auth Tests (`agent/tests/`):**
   - Verify `agent/channels/eve.ts` JWT verifier accepts valid QueueMind HS256 tokens and rejects expired/tampered/missing tokens in non-dev mode.
3. **Frontend Unit & Component Tests (`web/`):**
   - Vitest + React Testing Library tests for:
     - Priority badge sorting/rendering, unverified social handle warnings, missing-info chips, and mock-adapter disclaimers.
     - Role-aware rendering (agent vs manager vs ops_lead vs admin) verifying UI controls match server permissions.
     - API client / BFF proxy error mapping (`401`, `403`, `409`, `410`, `429`, `503`).
4. **End-to-End Integration Verification:**
   - Playwright (or headless integration smoke test against live Uvicorn + SQLite/PostgreSQL + built Next.js server): sign in -> inspect `CASE-0003` (`P0_CRITICAL`) -> assign -> trigger assessment -> propose approval -> switch user to manager -> approve -> execute mock adapter (`real_side_effect=false`) -> verify hash chain on `/audit`.
   - `npm run build` / `tsc` / `ruff check .` / `pytest -v` / `eve eval --exclude-tag live`.

---

## 9. Phased Implementation Sequence

1. **Stage 1 — Backend Dashboard Endpoints & Auth Bridge:** Implement the 5 new/extended FastAPI endpoints + `iss`/`aud` JWT claims + comprehensive Pytest unit/RBAC/IDOR coverage; verify `pytest -v` and `ruff check .`.
2. **Stage 2 — Eve Channel Auth Alignment:** Wire `agent/channels/eve.ts` to verify QueueMind HMAC JWTs cleanly alongside `localDev()`, keeping existing `eve eval` suites green (`npm run typecheck`, `npm test`, `eve build`, mock `eve eval`).
3. **Stage 3 — Next.js Operator Dashboard Scaffold & BFF Auth:** Create `web/` (Next.js App Router + Tailwind CSS), implement `/api/auth/*` (`HttpOnly` cookie session), `/api/backend/[...path]`, `/api/eve/[...path]`, `/login`, and `AppShell`.
4. **Stage 4 — Core Operator Views:** Build `/` Queue Workspace, `/cases/[caseRef]` Case Investigation Workspace (timeline, intelligence explanation, evidence, missing info, triage controls, approvals, mock execution with clear disclaimers), and `/approvals` Approvals Inbox.
5. **Stage 5 — Copilot, Audit Explorer & Admin Console:** Embed `/assistant` and Case Copilot drawer via `useEveAgent`, build `/audit` integrity verifier & log explorer, and `/admin/users` + `/metrics` telemetry view.
6. **Stage 6 — Deployment Integration, Verification & Docs:** Add `web/Dockerfile`, wire `web` service in `docker-compose.yml`, run full frontend tests + E2E smoke tests + backend regression suite + Eve checks, and write Phase 5 completion documentation.
