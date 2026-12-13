# Operations Runbook

## Health, Readiness & Metrics Probes

- **`GET /health`** (unauthenticated): Liveness check running `SELECT 1`. Returns `200` (`database_connected: true`) or `503`.
- **`GET /ready`** (unauthenticated): Production readiness gate checking `validate_production_settings()`, database connectivity, and presence of all 14 required schema tables (`REQUIRED_SCHEMA_TABLES`). Returns `503` if any required table or production secret is missing.
- **`GET /metrics`** (authenticated `ops_lead` or `admin`): Tenant-scoped JSON telemetry reporting `requests_total`, `server_errors_total`, `error_rate`, `latency_ms` (`p50_ms`, `p95_ms`, `max_ms`), `queue_size`, `cases_by_priority`, `pending_approvals`, and `agent_execution_failures_total`.
- **Eve Health (`GET /eve/v1/health` on port `4274`):** Public channel liveness returning `{"ok":true,"status":"ready",...}`.

## Structured Logging

FastAPI emits single-line JSON logs via `JsonLogFormatter` (`queuemind/observability/logging.py`) containing `timestamp`, `level`, `logger`, `message`, `correlation_id`, HTTP method/path, `status_code`, and `duration_ms`. `Bearer` tokens, `sk-...` API keys, password fields, and PostgreSQL DSNs are redacted to `[REDACTED]`.

## Audit Integrity Verification

Verify all hash-chained `audit_logs` records per tenant:

- **CLI:**
  ```bash
  .venv/bin/python -m scripts.verify_audit
  ```
- **API / Dashboard:** Navigate to `/audit` (`ops_lead` or `admin`) and click **Verify Hash Chain**, or call `GET /audit/verify`.

Any non-zero exit code or `valid: false` response indicates hash-chain breakage or unsealed records and requires database audit investigation.

## Operator Walkthrough & Public Hackathon Demo Flow

On dedicated hackathon/demo deployments (where public non-production demo accounts have been provisioned with `QUEUEMIND_ENV=demo QUEUEMIND_ENABLE_DEMO_USERS=true python -m scripts.seed_demo_users`), evaluators may use the shared password `QueueMindDemo2026!` with `demo-agent`, `demo-agent-2`, `demo-manager`, `demo-ops`, or `demo-admin` on the `default` tenant. *(Never enable these public accounts in real production.)*

1. **Sign In (`/login`):** Enter operator credentials (and optional tenant slug, defaulting to `default`).
2. **Triage Queue (`/`):** Review cases sorted `P0_CRITICAL` -> `P4_LOW`, filter by priority/status/category/search, and monitor KPIs.
3. **Investigate Case (`/cases/[caseRef]`):** Review customer identities (distinguishing verified vs unverified social handles), chronological messages, attachment metadata notices, and deterministic evidence/missing-info fields.
4. **Re-run Assessment / Triage:** Trigger `Re-run Assessment`, assign team/operator (`support_manager`+ only), or advance workflow status (`P0`/`P1`/`ESCALATED` closure requires `support_manager`+ and a reason).
5. **Eve Assistant (`/assistant`):** Ask triage or history questions via streaming `useEveAgent`, delegate read-only record checks (`verification_specialist`), or generate evidence-grounded customer response drafts (`response_drafting_specialist`); confirm any `request_action_approval` HITL card to create a `PENDING` approval in FastAPI.
6. **Approve & Execute (`/cases/[caseRef]`):** Sign in as a **different** `support_manager`, `ops_lead`, or `admin` (`demo-manager` / `demo-ops` / `demo-admin`), approve/reject `PENDING` proposals or response drafts from `demo-agent`, and explicitly trigger simulated mock execution/delivery (`Idempotency-Key`, `real_side_effect=false`).
7. **Audit & Admin (`/audit`, `/admin`):** `ops_lead`/`admin` (`demo-ops`, `demo-admin`) inspect global logs and verify hash integrity (`GET /audit/verify`); `admin` (`demo-admin`) provisions new tenant operators.
