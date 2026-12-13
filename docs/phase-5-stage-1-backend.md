# QueueMind AI — Phase 5 Stage 1: Backend Dashboard Endpoints & Auth Foundation

**Branch:** `feat/phase-5-operator-dashboard`  
**Scope:** Backend API, Pydantic v2 schemas, JWT issuer/audience claims, RBAC, and tenant isolation (no `web/` frontend and no Eve channel modifications yet).

---

## 1. Endpoints Implemented & Updated

| Method | Endpoint | Auth / Role | Contract & Purpose |
|---|---|---|---|
| `GET` | `/approvals` | Authenticated (`CurrentPrincipal`) | Tenant-scoped approvals inbox with optional `?status=`, bounded pagination (`limit` 1–200, `offset` >= 0), newest-first ordering (`created_at DESC, id DESC`), enriched `case_reference`, `case_title`, `case_priority`, `case_category`, and matching `execution` (`ExternalActionExecutionRead \| null`). |
| `GET` | `/cases/{case_id}/audit` | Authenticated (`CurrentPrincipal`) | Tenant-verified chronological case audit timeline (`sequence_number ASC`) returning `AuditLogDetailRead` (`sequence_number`, `prev_hash`, `record_hash`, `target_type`, `target_id`). Returns `404` on foreign-tenant case IDs. |
| `GET` | `/audit/logs` | `ops_lead`, `admin` | Tenant-scoped paginated audit log explorer (`action`, `case_id`, `actor_id` filters; `limit` 1–200, `offset` >= 0) returning `AuditLogListResponse(items, total, limit, offset)` newest first (`sequence_number DESC`). |
| `POST` | `/cases/{case_id}/assign` | `support_manager`, `ops_lead`, `admin` | Assigns validated `SupportTeam` (`assigned_team`) and/or active tenant `User` (`assigned_agent`) inside an atomic conditional `UPDATE` excluding `CLOSED` cases; records `CASE_ASSIGNED` in `AuditLog`; preserves case `priority` and `risk_assessments`. |
| `POST` | `/cases/{case_id}/status` | Authenticated (manager+ required for P0/P1/escalated closure) | Executes validated `CaseStatus` transitions (`ALLOWED_CASE_STATUS_TRANSITIONS`), optional `expected_status` optimistic concurrency check, manages `resolved_at`, rejects priority mutation (`extra="forbid"`), and audits `CASE_STATUS_UPDATED`. |
| `GET` | `/users` | `support_manager`, `ops_lead`, `admin` | Returns tenant-scoped safe `UserRead` operator directory (`id`, `tenant_id`, `username`, `display_name`, `role`, `is_active`, `created_at` — never `password_hash`) with optional `role`, `is_active`, `limit`, `offset`. |
| `GET` | `/queue` | Authenticated (`CurrentPrincipal`) | Extended with optional SQL-level filters: `priority`, `status`, `category`, and `search` (`case_reference`, `title`, `order_reference`, `product_name`, `Customer.display_name` with `%`/`_` wildcard escaping), preserving priority ordering and existing parameterless contract. |

---

## 2. Request & Response Schemas ([queuemind/schemas/api.py](file:///home/arunthakur/QueueMind/queuemind/schemas/api.py))

- `ApprovalQueueItem`: `approval: ApprovalRead`, `case_reference`, `case_title`, `case_priority`, `case_category`, `execution: ExternalActionExecutionRead | None`
- `AuditLogDetailRead`: `id`, `tenant_id`, `case_id`, `actor_type`, `actor_id`, `action`, `target_type`, `target_id`, `details`, `sequence_number`, `prev_hash`, `record_hash`, `created_at`
- `AuditLogListResponse`: `items: list[AuditLogDetailRead]`, `total: int`, `limit: int`, `offset: int`
- `CaseAssignRequest` (`extra="forbid"`): `assigned_team: SupportTeam | None = None`, `assigned_agent: str | None = None`
- `CaseStatusUpdateRequest` (`extra="forbid"`): `status: CaseStatus`, `reason: str | None = None`, `expected_status: CaseStatus | None = None`

---

## 3. RBAC Matrix

| Capability | `support_agent` | `support_manager` | `ops_lead` | `admin` |
|---|---|---|---|---|
| `GET /queue`, `GET /cases/*`, `GET /approvals` | Allow | Allow | Allow | Allow |
| `GET /cases/{id}/audit` | Allow | Allow | Allow | Allow |
| `POST /cases/{id}/status` (non-closing OR `P2`/`P3`/`P4` resolution) | Allow | Allow | Allow | Allow |
| `POST /cases/{id}/status` (`RESOLVED`/`CLOSED` on `P0_CRITICAL`, `P1_HIGH`, `ESCALATED`) | **403 + Audit** | Allow (reason req.) | Allow (reason req.) | Allow (reason req.) |
| `POST /cases/{id}/assign` | **403 + Audit** | Allow | Allow | Allow |
| `GET /users` | **403 + Audit** | Allow | Allow | Allow |
| `GET /audit/logs`, `GET /audit/verify` | **403 + Audit** | **403 + Audit** | Allow | Allow |
| `POST /users` | **403 + Audit** | **403 + Audit** | **403 + Audit** | Allow |

**Least-Privilege Decision on `GET /users`:** Because `POST /cases/{case_id}/assign` is restricted to `support_manager`, `ops_lead`, and `admin`, `GET /users` is identically restricted to those roles so `support_agent` cannot enumerate tenant operator accounts.

---

## 4. Case Status Transition Rules

Terminal state `CLOSED` permits **no outbound transitions** (`409 Conflict`). Transitioning into `NEW` or redundant same-status writes are disallowed (`409 Conflict`).

| Current `CaseStatus` | Permitted Target `CaseStatus` Values |
|---|---|
| `NEW` | `TRIAGED`, `ASSIGNED`, `IN_PROGRESS`, `AWAITING_CUSTOMER`, `AWAITING_APPROVAL`, `ESCALATED`, `RESOLVED`, `CLOSED` |
| `TRIAGED` | `ASSIGNED`, `IN_PROGRESS`, `AWAITING_CUSTOMER`, `AWAITING_APPROVAL`, `ESCALATED`, `RESOLVED`, `CLOSED` |
| `ASSIGNED` | `TRIAGED`, `IN_PROGRESS`, `AWAITING_CUSTOMER`, `AWAITING_APPROVAL`, `ESCALATED`, `RESOLVED`, `CLOSED` |
| `IN_PROGRESS` | `TRIAGED`, `ASSIGNED`, `AWAITING_CUSTOMER`, `AWAITING_APPROVAL`, `ESCALATED`, `RESOLVED`, `CLOSED` |
| `AWAITING_CUSTOMER` | `TRIAGED`, `ASSIGNED`, `IN_PROGRESS`, `AWAITING_APPROVAL`, `ESCALATED`, `RESOLVED`, `CLOSED` |
| `AWAITING_APPROVAL` | `TRIAGED`, `ASSIGNED`, `IN_PROGRESS`, `AWAITING_CUSTOMER`, `ESCALATED`, `RESOLVED`, `CLOSED` |
| `ESCALATED` | `IN_PROGRESS`, `AWAITING_CUSTOMER`, `AWAITING_APPROVAL`, `RESOLVED`, `CLOSED` |
| `RESOLVED` | `CLOSED` |
| `CLOSED` | *(none — terminal)* |

- Moving into `RESOLVED` or `CLOSED` populates `resolved_at` if unset.
- Resolving or closing `P0_CRITICAL`, `P1_HIGH`, or `ESCALATED` cases requires `support_manager`/`ops_lead`/`admin` and a non-empty `reason`.

---

## 5. Tenant Isolation & Concurrency Behavior

- Every query and update filters by `principal.tenant_id`.
- Foreign-tenant case lookups on `/cases/{id}/audit`, `/cases/{id}/assign`, and `/cases/{id}/status` return `404` and log `CROSS_TENANT_ACCESS_BLOCKED`.
- Assigning an `assigned_agent` belonging to another tenant returns `404` and records `CASE_ASSIGN_CROSS_TENANT_BLOCKED`.
- Filtering `GET /audit/logs?case_id=<foreign-uuid>` strictly filters `AuditLog.tenant_id == principal.tenant_id`, returning `total=0, items=[]`.
- `POST /cases/{id}/assign` and `POST /cases/{id}/status` use conditional SQL `UPDATE` statements (`WHERE id = ... AND tenant_id = ... AND ...`) returning `409 Conflict` on concurrent races.

---

## 6. JWT Claim Policy ([queuemind/security/tokens.py](file:///home/arunthakur/QueueMind/queuemind/security/tokens.py))

- Newly minted HS256 JWTs emit `iss="queuemind-api"` (`JWT_ISSUER`) and `aud="queuemind"` (`JWT_AUDIENCE`).
- Validation rules in `decode_access_token`:
  - Mismatched `iss` or `aud` is always rejected (`401`).
  - Partial claims (`iss` without `aud` or `aud` without `iss`) are always rejected (`401`).
  - Pre-Stage-1 legacy tokens missing **both** `iss` and `aud` remain temporarily accepted (`is_legacy=True`) when `QUEUEMIND_AUTH_REQUIRE_ISSUER_AUDIENCE=false` (default) for zero-downtime rollout, and are rejected when `QUEUEMIND_AUTH_REQUIRE_ISSUER_AUDIENCE=true`.

---

## 7. Test Results & Verification

- `.venv/bin/pytest -v`: **`82 passed` (`0 failed`)** in `45.39s` (`71` Phase 1–4 baseline/PostgreSQL/security/governance/intelligence tests + `11` new Stage 1 tests in [test_jwt_claims.py](file:///home/arunthakur/QueueMind/tests/security/test_jwt_claims.py) and [test_stage1_dashboard_endpoints.py](file:///home/arunthakur/QueueMind/tests/api/test_stage1_dashboard_endpoints.py)).
- `.venv/bin/ruff check .`: **`All checks passed!`**

---

## 8. Known Limitations

1. **No reopen workflow:** `CLOSED` is strictly terminal (`CLOSED -> *` returns `409`); a future dedicated reopen endpoint can be added if support teams require formal reopening with mandatory audit reasons.
2. **Legacy JWT deprecation window:** `QUEUEMIND_AUTH_REQUIRE_ISSUER_AUDIENCE` defaults to `false` during Stage 1 rollout and should be flipped to `true` once all active Stage 0 tokens expire (`3600s` default TTL).
3. **Static team allowlist:** `SupportTeam` (`queuemind/enums.py`) defines `7` canonical teams rather than a dynamic per-tenant DB teams table.
4. **Pending Stage 2–6 work:** Eve `agent/channels/eve.ts` JWT verification (`Stage 2`) and the Next.js `web/` operator UI (`Stages 3–6`) are intentionally untouched in Stage 1.
