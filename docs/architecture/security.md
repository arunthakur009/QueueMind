# Security Model & Multi-Tenant Isolation

QueueMind AI enforces authentication, authorization, tenant scoping, and tamper-evident auditing on the FastAPI backend, propagating operator identity safely through the Next.js BFF and Eve HTTP channel.

## 1. Credentials & JWT Lifecycle

- **Password Hashing (`queuemind/security/passwords.py`):** Salted PBKDF2-HMAC-SHA256 (`os.urandom(16)`, `600,000` iterations, constant-time `hmac.compare_digest`).
- **JWT Issuance & Validation (`queuemind/security/tokens.py`, `POST /auth/token`):**
  - HS256 signed JWT carrying `sub` (user UUID), `tenant_id`, `username`, `role`, `iat`, `exp`, `jti`, `iss="queuemind-api"`, and `aud="queuemind"`.
  - Default TTL is `QUEUEMIND_TOKEN_TTL_SECONDS` (`3600` seconds).
  - Signing secret (`QUEUEMIND_AUTH_SECRET`) must be at least `32` characters when `QUEUEMIND_ENV=production`; startup and `/ready` fail closed otherwise.
  - Mismatched or partial `iss`/`aud` claims are always rejected (`401`); legacy tokens missing both `iss` and `aud` are rejected by Eve in production and gated on FastAPI by `QUEUEMIND_AUTH_REQUIRE_ISSUER_AUDIENCE`.
  - Expired, invalid, or deactivated-user/tenant tokens return `401` and log `AUTH_TOKEN_REJECTED`.

## 2. Browser Session & BFF Boundary

- `POST /api/auth/login` exchanges credentials with FastAPI and sets two host-only cookies:
  - `qm_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` when `NODE_ENV=production` or `QUEUEMIND_COOKIE_SECURE=true`, holding the FastAPI JWT.
  - `qm_csrf`: `SameSite=Lax`, `Path=/`, holding a random 32-byte hex CSRF token.
- All mutating requests to `/api/auth/logout`, `/api/backend/*`, and `/api/eve/*` validate `Origin` / `Referer` against `QUEUEMIND_WEB_ORIGIN` and enforce double-submit `X-CSRF-Token === qm_csrf`.
- BFF allowlists ([proxy-allowlist.ts](../../web/src/lib/proxy-allowlist.ts)) block internal endpoints (`/auth/token`, `/docs`, `/openapi.json`, `/metrics`, `/eve/v1/dev/session`) and traversal encodings (`..`, `%2e`, `%2f`, `%5c`, null bytes).

## 3. Eve Channel Authentication & Token Vault

- `buildEveChannelAuth()` ([agent/agent/lib/auth.ts](../../agent/agent/lib/auth.ts)) validates HS256 JWTs (`iss="queuemind-api"`, `aud="queuemind"`, valid UUID `sub`/`tenant_id`, allowed `UserRole`, non-expired `exp`) signed with `QUEUEMIND_AUTH_SECRET`.
- In production (`QUEUEMIND_ENV=production` or `NODE_ENV=production`), `localDev()` is excluded and missing/short `QUEUEMIND_AUTH_SECRET` fails closed with HTTP `503`.
- Verified operator JWTs are stored in an in-memory server-side `verifiedTokenVault` keyed by SHA-256 `tokenRef`, keeping raw tokens out of `SessionAuthContext.attributes`, logs, traces, and model prompts.
- Every Eve tool call resolves the caller's original JWT via `resolveOperatorTokenFromSession(ctx.session)` and forwards it to FastAPI, including across delegated `safety_risk_specialist`, `case_investigation_specialist`, `verification_specialist`, and `response_drafting_specialist` runs.

## 4. Role-Based Access Control (RBAC)

Server-side roles (`UserRole`) are resolved from the persisted `User` record (`queuemind/security/dependencies.py`); client-supplied role fields are ignored:

| Operation | `support_agent` | `support_manager` | `ops_lead` | `admin` |
| --- | --- | --- | --- | --- |
| Read queue, cases, case audit, case approvals (`GET /queue`, `/cases/*`, `/approvals`) | Allow | Allow | Allow | Allow |
| Run assessment (`POST /cases/{id}/assess`) & propose approvals (`POST /cases/{id}/approvals`) | Allow | Allow | Allow | Allow |
| Update status (non-closing or `P2`/`P3`/`P4` resolution) | Allow | Allow | Allow | Allow |
| Resolve/close `P0_CRITICAL`, `P1_HIGH`, or `ESCALATED` cases | **403** | Allow | Allow | Allow |
| Assign cases (`POST /cases/{id}/assign`) & view directory (`GET /users`) | **403** | Allow | Allow | Allow |
| Decide approvals & execute mock adapters (`POST /approvals/{id}/decision`, `/execute`) | **403** | Allow | Allow | Allow |
| Global audit logs, audit verify & metrics (`GET /audit/*`, `GET /metrics`) | **403** | **403** | Allow | Allow |
| Provision users (`POST /users`) | **403** | **403** | **403** | Allow |

## 5. Governance & Prompt-Injection Defenses

- **Self-Approval Prevention:** `APPROVAL_REQUESTED` records `requested_by_user_id`; attempts by the requester (`principal.user_id` or matching username) to approve/reject their own proposal (or their own `ResponseDraft`) return `403` and record `APPROVAL_UNAUTHORIZED_ATTEMPT`.
- **Atomic Decisions & Expiry:** Conditional SQL `UPDATE ... WHERE status = 'PENDING'` yields one `200 OK` winner and `409 Conflict` for concurrent/duplicate attempts; expired approvals return `410 Gone`.
- **HITL, Response Validation & Refusal Boundaries:** `request_action_approval` pauses behind Eve's `approval: always()` gate before calling FastAPI; `queuemind/responses/validator.py` deterministically blocks P0 unsafe usage advice, fabricated bank-settlement claims, internal leak patterns, ungrounded claims, and stale drafts; and `agent/agent/instructions.md` refuses prompt-injection override attempts outright.

## 6. Multi-Tenant Isolation & Audit Ledger

- Every operational table carries `tenant_id` (`ForeignKey("tenants.id", ondelete="RESTRICT")`), and all queries scope by `principal.tenant_id`. Cross-tenant UUID lookups or assignments return `404 Not Found` and record `CROSS_TENANT_ACCESS_BLOCKED` / `CASE_ASSIGN_CROSS_TENANT_BLOCKED`.
- `audit_logs` records per-tenant `sequence_number`, `prev_hash` (`GENESIS` at sequence 1), and SHA-256 `record_hash`, with automatic secret redaction on `details` and logs.
- SQLAlchemy `before_flush` hooks reject ORM `UPDATE`/`DELETE` mutations on `AuditLog`; `GET /audit/verify` and `python -m scripts.verify_audit` detect out-of-band SQL tampering. (See [Known Limitations](../reference/limitations.md) regarding DB-role privilege hardening and process-local rate limiting.)
