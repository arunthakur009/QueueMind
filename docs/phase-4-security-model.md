# QueueMind AI — Phase 4 Security Model & Tenant Isolation

## 1. Authentication Architecture

QueueMind AI enforces bearer token authentication across all operational FastAPI routes:

- **Credential Storage (`queuemind/security/passwords.py`):**
  - Local user passwords are salted with 16 cryptographic random bytes (`os.urandom`) and hashed using PBKDF2-HMAC-SHA256 (`hashlib.pbkdf2_hmac`) at 600,000 iterations (`pbkdf2_sha256$<iterations>$<salt>$<digest>`).
  - Verification uses constant-time `hmac.compare_digest`.
- **Token Issuance & Validation (`queuemind/security/tokens.py`, `/auth/token`):**
  - Stateless signed HS256 JWT tokens carrying `sub` (user UUID), `tenant_id` (tenant UUID), `username`, `role` (`UserRole`), `iat`, `exp`, `jti`, `iss="queuemind-api"`, and `aud="queuemind"`.
  - Issuer/audience enforcement policy: tokens carrying `iss`/`aud` must match `"queuemind-api"` / `"queuemind"`; partial claim sets (`iss` without `aud` or vice versa) are always rejected. Pre-Stage-1 legacy tokens lacking both `iss` and `aud` remain temporarily accepted when `QUEUEMIND_AUTH_REQUIRE_ISSUER_AUDIENCE=false` (default) and are rejected when set to `true`.
  - Default TTL is controlled by `QUEUEMIND_TOKEN_TTL_SECONDS` (default `3600` seconds).
  - Signing key (`QUEUEMIND_AUTH_SECRET`) must be explicitly configured (>= 32 characters) whenever `QUEUEMIND_ENV=production`; ephemeral dev/test keys are used strictly outside production.
  - Expired, malformed, tampered, or inactive-user/inactive-tenant tokens return HTTP `401 Unauthorized` and log `AUTH_TOKEN_REJECTED` to `AuditLog`.

## 2. Role-Based Access Control (RBAC)

Server-side roles are defined in `queuemind/enums.py` (`UserRole`) and verified from the database-backed `AuthenticatedPrincipal` (`queuemind/security/dependencies.py`):

| Role | Read Queue / Cases / Inbox | Assign Cases / Read Users (`GET /users`) | Close P0/P1 Cases | Decide Approvals & Execute Mock Adapters | Global Audit Logs & Verify (`GET /audit/*`) | Provision Users (`POST /users`) |
|---|---|---|---|---|---|---|
| `support_agent` | Yes | **Denied (403)** | **Denied (403)** | **Denied (403)** | **Denied (403)** | **Denied (403)** |
| `support_manager` | Yes | Yes | Yes | Yes | **Denied (403)** | **Denied (403)** |
| `ops_lead` | Yes | Yes | Yes | Yes | Yes | **Denied (403)** |
| `admin` | Yes | Yes | Yes | Yes | Yes | Yes |

### Protections Implemented

1. **No client-supplied role trust:** Request payloads such as `ApprovalDecisionRequest.reviewer_role` are strictly ignored for authorization decisions (`queuemind/api/main.py`). Decisions check `principal.role` from the server-verified `User` record.
2. **Self-approval prevention:** Approval creation records `requested_by_user_id` inside the `APPROVAL_REQUESTED` `AuditLog` event. Even if an operator submits `requested_by="queuemind-operations-agent"`, the same authenticated user (`principal.user_id`) or matching `reviewed_by` username is rejected with HTTP `403 Forbidden` and audited as `APPROVAL_UNAUTHORIZED_ATTEMPT`.
3. **Race-safe atomic transitions:** Approval decisions execute an atomic conditional `UPDATE approvals ... WHERE id = :id AND tenant_id = :tenant_id AND status = 'PENDING'`, ensuring concurrent decision requests yield strictly one `200 OK` winner and `409 Conflict` for subsequent/concurrent attempts.
4. **External execution gating:** Approved actions do not execute automatically. Execution requires `POST /approvals/{id}/execute` by a `support_manager`, `ops_lead`, or `admin` with an explicit `Idempotency-Key`, strictly gated behind `ApprovalStatus.APPROVED`. Only non-executing mock adapters are registered in Phase 4.

## 3. Multi-Tenant Data Isolation Decision & Implementation

**Decision:** Implement schema-level and service-layer multi-tenancy now so organization boundaries cannot leak customer complaints, social handles, or approval controls.

- **Tenant Model (`Tenant`):** Every `User`, `Customer`, `ComplaintMessage`, `Case`, `RiskAssessment`, `Approval`, `AuditLog`, and `ExternalActionExecution` row owns a non-null `tenant_id` FK (`RESTRICT`).
- **Tenant-Scoped Uniqueness:** `case_reference` (`uq_cases_tenant_case_reference`), `(channel, external_message_id)`, `(tenant_id, username)`, and `(tenant_id, idempotency_key)` are scoped per tenant.
- **Query Scoping & IDOR Prevention:** Every FastAPI endpoint binds `principal.tenant_id` via `get_current_principal`. Direct UUID lookups against foreign tenants return `404 Not Found` and record a `CROSS_TENANT_ACCESS_BLOCKED` audit entry in the caller's tenant ledger.

## 4. Transport, Input, Rate-Limiting & Secret Redaction Controls

- **Sliding-Window Rate Limiting (`queuemind/security/rate_limit.py`):** Per-client IP buckets guard `/auth/token` (`QUEUEMIND_AUTH_RATE_LIMIT_REQUESTS`, default `20/min`) and operational API endpoints (`QUEUEMIND_RATE_LIMIT_REQUESTS`, default `120/min`), returning `429 Too Many Requests` with `Retry-After`.
- **Payload Size Guards:** `QUEUEMIND_MAX_REQUEST_BYTES` (default `262144` bytes / 256 KiB) rejects oversized payloads with `413 Content Too Large`.
- **Explicit CORS (`QUEUEMIND_CORS_ORIGINS`):** Defaults strictly to `["http://localhost:3000"]` with explicit allowed methods/headers and `allow_credentials=False`.
- **Secret Redaction (`queuemind/audit/ledger.py`, `queuemind/observability/logging.py`):** Structured JSON logs and `AuditLog.details` redact API keys (`sk-...`), `Bearer` tokens, password fields, and PostgreSQL DSNs. Global `SQLAlchemyError` and unhandled exception handlers return generic `503`/`500` JSON bodies.

## 5. Tamper-Evident Audit Ledger

- Each tenant's `AuditLog` entries maintain a monotonic `sequence_number`, `prev_hash` (`GENESIS` for record 1), and SHA-256 `record_hash` computed over canonical JSON fields (`id`, `tenant_id`, `sequence_number`, `created_at`, `actor_type`, `actor_id`, `action`, `target_type`, `target_id`, `case_id`, `details`, `prev_hash`).
- Application-level ORM `UPDATE`/`DELETE` on `AuditLog` raises `AuditImmutabilityError` via SQLAlchemy `before_flush`.
- Verification is reproducible via `GET /audit/verify` (`ops_lead`/`admin`) or `.venv/bin/python -m scripts.verify_audit`.

## 6. Known Limitations & Remaining Security Risks

1. **In-process rate limiter:** `SlidingWindowRateLimiter` uses process-local memory; multi-worker / multi-instance production deployments require Redis or API-gateway rate limiting.
2. **Row-Level Security (RLS):** Tenant isolation is enforced at the SQLAlchemy/FastAPI service layer; PostgreSQL RLS policies are not yet enabled for direct SQL access paths.
3. **Database-role enforcement on `audit_logs`:** ORM hooks block application mutation, and verification detects out-of-band SQL edits/deletions/reordering, but production PostgreSQL deployments should also revoke `UPDATE`/`DELETE` privileges on `audit_logs` from the application DB role.
4. **No MFA, token revocation list, or enterprise SSO (OIDC/SAML):** Short-lived stateless JWTs are used without a distributed blocklist.
