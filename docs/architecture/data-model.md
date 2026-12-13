# Data Model & Migrations

QueueMind AI uses SQLAlchemy 2.x ORM models (`queuemind/db/models.py`) and Alembic (`alembic/`) targeting **PostgreSQL 16** in production and **SQLite** for local development/testing.

## Entity Overview

```mermaid
erDiagram
    tenants ||--o{ users : owns
    tenants ||--o{ customers : owns
    tenants ||--o{ complaint_messages : owns
    tenants ||--o{ cases : owns
    tenants ||--o{ risk_assessments : owns
    tenants ||--o{ approvals : owns
    tenants ||--o{ audit_logs : owns
    tenants ||--o{ external_action_executions : owns

    customers ||--o{ customer_identities : has
    customers ||--o{ complaint_messages : sends
    customers ||--o{ cases : files

    cases ||--o{ case_messages : links
    complaint_messages ||--o{ case_messages : linked_to
    cases ||--o{ risk_assessments : assessed_by
    cases ||--o{ approvals : governs
    approvals ||--o| external_action_executions : executes
    cases ||--o{ audit_logs : logs
```

## Core Tables

| Table | Purpose | Key Constraints & Indexes |
| --- | --- | --- |
| `tenants` | Organization isolation boundary | Unique `slug` |
| `users` | Operator accounts & PBKDF2 hashes | Unique `(tenant_id, username)` (`uq_users_tenant_username`) |
| `customers` | Customer profile records | `tenant_id` FK (`RESTRICT`) |
| `customer_identities` | Channel handles (`email`, `instagram`, `x`, `website_chat`) with explicit `verified` boolean | Unique `(tenant_id, channel, external_identifier)`, cascade delete with customer |
| `complaint_messages` | Immutable inbound complaint messages (`raw_text`, JSON `metadata`, JSON `attachments`) | Index `ix_complaint_messages_channel_received_at`, unique `(tenant_id, channel, external_message_id)` |
| `cases` | Consolidated customer support issues (`case_reference`, `category`, `status`, `priority`) | Unique `(tenant_id, case_reference)`, index `ix_cases_tenant_priority_status` |
| `case_messages` | Many-to-many chronological link (`PRIMARY`, `FOLLOW_UP`, `DUPLICATE`, `CROSS_CHANNEL`) | Composite FK to `cases` and `complaint_messages` (`CASCADE`) |
| `risk_assessments` | Persisted deterministic category, priority, `risk_score`, `confidence`, `risk_types`, `evidence`, `missing_information`, `explanation` | `cases.id` FK (`CASCADE`) |
| `approvals` | Human-in-the-loop proposals (`action_type`, `proposed_action`, `status`, `expires_at`) | Unique `(tenant_id, idempotency_key)` |
| `external_action_executions` | Idempotent execution log for mock adapters (`real_side_effect`, `external_reference`, status) | Unique `approval_id` (`uq_external_exec_one_per_approval`), unique `(tenant_id, idempotency_key)` |
| `audit_logs` | Per-tenant hash-chained events (`sequence_number`, `prev_hash`, `record_hash`, redacted JSON `details`) | Index `ix_audit_logs_tenant_seq`, `cases.id` FK (`SET NULL`) |

## Domain Enumerations (`queuemind/enums.py`)

- `Channel`: `email`, `website_chat`, `instagram`, `x`
- `Priority`: `P0_CRITICAL`, `P1_HIGH`, `P2_ELEVATED`, `P3_NORMAL`, `P4_LOW`, `UNCLASSIFIED`
- `CaseStatus`: `NEW`, `TRIAGED`, `ASSIGNED`, `IN_PROGRESS`, `AWAITING_CUSTOMER`, `AWAITING_APPROVAL`, `ESCALATED`, `RESOLVED`, `CLOSED`
- `CaseCategory`: `PRODUCT_SAFETY`, `PRODUCT_DEFECT`, `DELIVERY`, `REFUND`, `CANCELLATION`, `INSTALLATION`, `LEGAL`, `FRAUD`, `GENERAL`
- `ApprovalStatus`: `PENDING`, `APPROVED`, `REJECTED`, `CANCELLED`
- `UserRole`: `support_agent`, `support_manager`, `ops_lead`, `admin`
- `ExternalActionStatus`: `EXECUTION_INITIATED`, `EXECUTION_SUCCEEDED`, `EXECUTION_FAILED`

## Alembic Migration Chain

1. `d8c4f10ab7a3_initial_schema.py` — Core complaint, case, customer, identity, assessment, approval, and audit tables.
2. `52256634f0c9_phase4_hardening.py` — Adds `tenants`, `users`, `external_action_executions`, `tenant_id` scoping, audit hash-chain columns, and query indexes.
3. `c7d8e9f0a1b2_backfill_legacy_audit_hash_chain.py` — Non-destructively seals any pre-existing unhashed `audit_logs` rows per tenant so `verify_audit` passes cleanly after upgrades from `d8c4f10ab7a3`.
