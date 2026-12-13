# Request Lifecycle

This document traces authentication, BFF API calls, Eve streaming, and the 6-state human-in-the-loop (HITL) approval lifecycle.

## 1. Authentication & Same-Origin BFF Flow

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as Next.js BFF (/api/*)
    participant F as FastAPI (/auth/*, /queue)
    B->>W: POST /api/auth/login {username, password, tenant_slug}
    W->>F: POST /auth/token
    F-->>W: 200 {access_token, expires_in, user}
    W-->>B: Set-Cookie qm_session (HttpOnly) + qm_csrf; JSON {authenticated: true, user}
    B->>W: POST /api/backend/cases/CASE-0003/assess (Cookie + X-CSRF-Token)
    W->>W: Validate Origin + CSRF + allowlist
    W->>F: POST /cases/CASE-0003/assess (Authorization: Bearer <jwt>, X-Correlation-ID)
    F-->>W: 200 AssessCaseResponse
    W-->>B: 200 JSON (JWT never leaves server)
```

## 2. Eve Operations Assistant & 6-State HITL Boundary

QueueMind strictly separates **agent proposals**, **Eve HITL prompt confirmation**, **backend approval**, and **backend execution**:

```mermaid
sequenceDiagram
    participant B as Operator Browser
    participant W as Next.js Eve Proxy (/api/eve/*)
    participant E as Eve Channel (:4274)
    participant F as FastAPI (:8000)

    B->>W: POST /api/eve/v1/session {message} (Cookie + X-CSRF-Token)
    W->>E: POST /eve/v1/session (Authorization: Bearer <jwt>)
    E->>E: verifyQueueMindJwt -> store JWT in verifiedTokenVault -> SessionAuthContext
    E-->>W: NDJSON stream (interaction.opened for request_action_approval)
    Note over E,F: State 1-2: Tool proposal paused at HITL gate; 0 FastAPI approvals exist yet
    B->>W: POST /api/eve/v1/session/{id} {answers: [{interactionId, optionId: "approve"}]}
    W->>E: Forward operator response
    E->>F: POST /cases/{id}/approvals (caller JWT from vault)
    F-->>E: 201 ApprovalRead (status: PENDING)
    Note over F: State 3: PENDING approval persisted; 0 external executions exist
    B->>W: POST /api/backend/approvals/{id}/decision {decision: "APPROVED"}
    W->>F: Manager/Ops/Admin decides (self-approval & agent role rejected with 403)
    F-->>W: 200 ApprovalRead (status: APPROVED)
    B->>W: POST /api/backend/approvals/{id}/execute (Idempotency-Key + X-CSRF-Token)
    W->>F: Execute mock adapter
    F-->>W: 200 ExternalActionExecutionRead (EXECUTION_SUCCEEDED, real_side_effect=false)
```

| State | Meaning | Enforced By |
| --- | --- | --- |
| 1. Tool proposal | Agent requests `request_action_approval` | Eve runtime |
| 2. HITL pending | `interaction.opened` waits for operator confirmation (`0` DB approvals yet) | Eve `approval: always()` / `user-approval` |
| 3. Approval created | FastAPI persists `PENDING` `Approval` (`POST /approvals/{id}/execute` -> `409`) | FastAPI + Zod tool |
| 4. Approved | Different `support_manager`/`ops_lead`/`admin` records `APPROVED` | FastAPI RBAC + anti-self-approval |
| 5. Rejected / Expired | Reviewer rejects (`REJECTED`) or past `expires_at` (`410 Gone`) | FastAPI atomic update |
| 6. Executed | Explicit `POST /approvals/{id}/execute` with `Idempotency-Key` records `EXECUTION_SUCCEEDED` (`real_side_effect=false`) | FastAPI + mock adapters |
