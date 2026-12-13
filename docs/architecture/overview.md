# Architecture Overview

QueueMind AI is a customer-support operations platform designed to triage incoming complaints by **actual customer safety, legal exposure, and suspected fraud risk** rather than emotional tone, arrival order, or social-media visibility.

## Core Design Principle

**AI agents assist investigation and communication; the Python FastAPI backend owns all deterministic decisions, persistence, access control, and side-effect boundaries.**

| Responsibility | FastAPI Backend (`queuemind/`) | Eve Agent Runtime (`agent/`) | Operator Dashboard (`web/`) |
| --- | --- | --- | --- |
| Classification, risk detection, priority (`P0`–`P4`) | Authoritative deterministic logic | Calls `assess_case` tool; explains results | Displays backend assessments verbatim |
| Multi-tenant scoping & RBAC | Server-side enforcement on every route | Forwards caller JWT per session | Presentation convenience only |
| Approvals & external execution | `PENDING` -> `APPROVED`/`REJECTED` -> idempotent mock execute | `request_action_approval` gated by Eve HITL | Renders approval forms & execution receipts |
| Audit trail | SHA-256 hash-chained `audit_logs` + `/audit/verify` | Propagates `X-Correlation-ID` | Renders case & tenant audit views |

## System Topology

```mermaid
flowchart LR
    Browser["Operator Browser"] -->|Same-origin HTTPS/HTTP + HttpOnly Cookie| NextBFF["Next.js App & BFF (web/, :3000)"]
    NextBFF -->|"/api/backend/* (Bearer JWT + X-Correlation-ID)"| FastAPI["FastAPI Backend (queuemind/, :8000)"]
    NextBFF -->|"/api/eve/* (Bearer JWT + NDJSON stream)"| Eve["Vercel Eve Runtime (agent/, :4274)"]
    Eve -->|"Typed tools + caller JWT"| FastAPI
    FastAPI -->|"SQLAlchemy 2.x"| Postgres[("PostgreSQL 16 / SQLite")]
    Eve -->|"AI SDK 7 / OpenRouter or Mock"| LLM["LLM Provider"]
```

## Service Boundaries

1. **FastAPI Backend ([queuemind/api/main.py](../../queuemind/api/main.py)):**
   - Runs the deterministic complaint intelligence engine (`queuemind/intelligence/`), multi-channel intake (`queuemind/intake/`), read-only verification helpers (`queuemind/verification/`), and evidence-grounded response draft lifecycle & simulated delivery (`queuemind/responses/`).
   - Enforces PBKDF2-HMAC-SHA256 passwords, HS256 JWT validation, four-role RBAC, tenant isolation, rate limiting, and hash-chained audit logging.
   - Exposes readiness/health/metrics endpoints and non-executing mock integration adapters (`queuemind/integrations/`, `queuemind/responses/delivery.py`).
2. **Vercel Eve Agent Runtime ([agent/](../../agent/README.md)):**
   - Exposes the Eve HTTP channel (`/eve/v1/*`) on port `4274` using HS256 JWT channel authentication ([agent/agent/channels/eve.ts](../../agent/agent/channels/eve.ts)).
   - Coordinates the root Operations Agent and four specialist subagents (`safety_risk_specialist`, `case_investigation_specialist`, `verification_specialist`, `response_drafting_specialist`) backed by typed FastAPI tools (`agent/agent/tools/` and subagent tools).
   - Pauses consequential proposals (`request_action_approval`) behind Eve's native HITL approval gate (`approval: "user-approval"` + `always()`).
3. **Next.js Operator Dashboard & BFF ([web/](../../web/README.md)):**
   - Serves operator views (`/`, `/cases/[caseRef]`, `/assistant`, `/audit`, `/admin`, `/login`) on port `3000`.
   - Keeps FastAPI JWTs inside server-managed `HttpOnly` cookies (`qm_session`), enforces CSRF (`Origin` + `X-CSRF-Token`), and restricts upstream paths via [proxy-allowlist.ts](../../web/src/lib/proxy-allowlist.ts).

## Further Reading

- [Backend Architecture](backend.md)
- [Eve Agent Runtime](agent-runtime.md)
- [Operator Dashboard & BFF](dashboard.md)
- [Security & Multi-Tenancy](security.md)
- [Data Model](data-model.md)
- [Request Lifecycle](request-lifecycle.md)
