# Known Limitations & Deployment Scope

## Deployment Scope Distinction

All container validation recorded in this repository was executed using **Podman `4.9.3` / `podman-compose` `1.0.6`** as a **real production-mode container test with seeded PostgreSQL and authenticated traffic**, **not** a production infrastructure deployment (no external KMS/secrets manager, TLS termination, multi-node high availability, or external alerting).

## Architectural & Operational Limitations

1. **Docker Engine deployment untested:** Container validation ran under Podman `4.9.3` and `podman-compose` `1.0.6`; Podman validation is not Docker Engine validation (`docker` / `docker compose` remains untested on this host).
2. **Live OpenRouter inference inside Compose untested without credentials:** Compose validation ran with `OPENROUTER_API_KEY` and `QUEUEMIND_AGENT_MODEL` unset in `.env` (live OpenRouter inference is validated separately via `npx eve eval live`).
3. **Mock-only external action & delivery adapters:** `MockPaymentRefundAdapter`, `MockOrderManagementAdapter`, `MockSocialResponseAdapter`, and `responses/delivery.py` mock channel adapters (`MockWebChatDeliveryAdapter`, `MockEmailDeliveryAdapter`, `MockInstagramDeliveryAdapter`, `MockXDeliveryAdapter`) always run in simulated mode (`real_side_effect = false`, `is_simulated = true`). QueueMind does not execute real payment refunds, order cancellations, or outbound customer communications.
4. **Process-local Eve token vault:** `verifiedTokenVault` stores verified operator JWTs in Node process memory (`agent/agent/lib/auth.ts`). Do not horizontally scale `agent` instances behind a non-sticky load balancer without shared session infrastructure.
5. **Process-local rate limiting & metrics:** `SlidingWindowRateLimiter` and `MetricsRegistry` operate in worker memory (`Dockerfile` launches `uvicorn ... --workers 2`), so rate-limit counters and request metrics are not shared across workers or replicas without Redis/external telemetry.
6. **Audit-chain detection vs database-level prevention:** SQLAlchemy `before_flush` hooks prevent ORM updates/deletes on `AuditLog` and `/audit/verify` detects hash-chain tampering, but application code alone does not prevent privileged direct SQL `UPDATE`/`DELETE` statements. Production PostgreSQL roles should revoke `UPDATE`/`DELETE` on `audit_logs`.
7. **Service-layer tenant scoping (no PostgreSQL RLS):** Tenant boundaries are enforced in FastAPI/SQLAlchemy queries; PostgreSQL Row-Level Security (RLS) policies are not configured for direct SQL clients.
8. **Full-stack E2E uses mock inference:** [test_live_stack_e2e.py](../../tests/integration/test_live_stack_e2e.py) runs live FastAPI + PostgreSQL 16 + Eve + Next.js with `QUEUEMIND_USE_MOCK_MODEL=1` for deterministic HTTP assertions; live LLM tool-calling evaluations are run separately via `npx eve eval live`.
9. **Dashboard UI placeholders & endpoint limits:**
   - `/approvals` renders [PlaceholderScreen.tsx](../../web/src/components/PlaceholderScreen.tsx); approval decisions and mock executions currently take place inside `/cases/[caseRef]`.
   - `GET /queue` returns a complete filtered list without server pagination (`limit`/`offset`); the dashboard paginates client-side.
   - `GET /audit/logs` filters `case_id` by UUID rather than human-readable `case_reference`.
   - `CLOSED` cases are strictly terminal (`409 Conflict` on outbound transitions); there is no reopen endpoint.
