# QueueMind AI — Core Data Layer

QueueMind AI is a hackathon project for **Problem 22: "The Angry Customer Queue"**. This repository currently implements the foundational data layer: domain schemas, SQLAlchemy 2.x ORM models, Alembic migrations, local SQLite persistence (PostgreSQL-compatible), and an idempotent seed script for the eight hackathon complaint messages.

> **Note:** All seeded customers, complaints, order references, and fixture classifications are **fictional hackathon demonstration data** from Problem 22. No AI agents, LLM integrations, or live external integrations are implemented in this phase.

---

## Data Architecture Overview

The data model separates **inbound messages** from **consolidated support cases** and **customer identities**:

- **`Customer`** (`customers`): A person or organisation submitting complaints (`id`, `display_name`, `email`, `phone`, `created_at`, `updated_at`).
- **`CustomerIdentity`** (`customer_identities`): Channel-specific handles (`channel`, `external_identifier`, `verified`). Social media handles (Instagram, X) are stored with `verified=False` unless independently verified.
- **`ComplaintMessage`** (`complaint_messages`): Immutable record of each inbound message across `email`, `website_chat`, `instagram`, and `x`. Preserves `raw_text`, `attachments` (JSON), and channel-specific `metadata` (JSON) without requiring order numbers or verified customer identities.
- **`Case`** (`cases`): Consolidated support issue with a human-readable `case_reference` (e.g., `CASE-0001`), `category`, `status`, `priority`, `order_reference`, `latest_customer_request`, and timestamps.
- **`CaseMessage`** (`case_messages`): Association table linking `Case` and `ComplaintMessage` with `linked_at` and `relationship_type` (`PRIMARY`, `FOLLOW_UP`, `DUPLICATE`, `CROSS_CHANNEL`).
- **`RiskAssessment`** (`risk_assessments`): Structured storage contract for priority, risk score, confidence, risk types, evidence, missing information, explanation, and `requires_human_review`.
- **`Approval`** (`approvals`): Human-in-the-loop approval record for future proposed actions.
- **`AuditLog`** (`audit_logs`): Audit trail for system, human, agent, and seed actions.

### Schema Relationships

```text
Customer 1 ──── * CustomerIdentity
Customer 1 ──── * ComplaintMessage
Customer 1 ──── * Case
Case     1 ──── * CaseMessage * ──── 1 ComplaintMessage
Case     1 ──── * RiskAssessment
Case     1 ──── * Approval
Case     1 ──── * AuditLog
```

---

## Environment Variables

Configure runtime settings via environment variables or a `.env` file (see `.env.example`):

| Variable | Description | Default |
|---|---|---|
| `QUEUEMIND_DATABASE_URL` | SQLAlchemy database URL (SQLite or PostgreSQL) | `sqlite:///./queuemind.db` |
| `QUEUEMIND_SQL_ECHO` | Enable SQLAlchemy SQL statement logging (`true`/`false`) | `false` |

---

## Setup & Commands

### 1. Create Virtual Environment & Install Dependencies

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

### 2. Initialize Database & Run Migrations

```bash
# Apply Alembic migrations to head
python -m scripts.init_db

# Or run Alembic directly
alembic upgrade head
```

To generate a new migration after model changes:

```bash
alembic revision --autogenerate -m "describe_change"
```

### 3. Seed the Hackathon Dataset

```bash
python -m scripts.seed
```

The seed script is **idempotent**: running it multiple times inserts only missing seed records without duplicating messages, customers, or cases, and without deleting existing user data.

### 4. Run Tests & Linting

```bash
pytest
ruff check .
```

---

## Seed Dataset Summary (8 Messages, 7 Cases)

All seed records are fictional demonstration fixtures derived from Problem 22:

| Case | Customer | Messages | Channel(s) | Initial Fixture Category | Initial Fixture Priority |
|---|---|---|---|---|---|
| `CASE-0001` | Arun Prakash | 2 (10 min apart, synthetic timestamps) | `email` | `CANCELLATION` | `P3_NORMAL` |
| `CASE-0002` | `@divya.cooks` | 1 | `instagram` | `PRODUCT_DEFECT` | `P2_ELEVATED` |
| `CASE-0003` | Lakshmi R. | 1 | `website_chat` | `PRODUCT_SAFETY` | `P0_CRITICAL` |
| `CASE-0004` | Mohit Jain | 1 | `email` | `REFUND` | `P3_NORMAL` |
| `CASE-0005` | `@techwithsam` | 1 | `x` | `FRAUD` | `P1_HIGH` |
| `CASE-0006` | Sunita | 1 | `website_chat` | `GENERAL` | `P4_LOW` |
| `CASE-0007` | A law firm | 1 (legal notice metadata) | `email` | `LEGAL` | `P1_HIGH` |

- **Arun Prakash (`CASE-0001`)** links both his delivery-update email (Message 1) and his follow-up cancellation/refund email 10 minutes later (Message 8), preserving both original texts and setting `latest_customer_request` to `"Cancellation and refund"`.
- Initial priority and category labels are demonstration fixtures only, not outputs from an AI model.
