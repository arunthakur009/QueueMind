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

---

## Deterministic Complaint Intelligence Engine

The `queuemind.intelligence` package implements a deterministic, LLM-free prioritisation pipeline that ranks **actual customer risk** above emotional tone or arrival order:

1. **Complaint Classifier** (`queuemind/intelligence/classifier.py`): Identifies the primary `CaseCategory` from message text (including Hinglish phrases) and attachment metadata, returning supporting evidence and confidence. For consolidated cases, the latest non-empty request determines the current primary category while preserving historical messages.
2. **Risk Detector** (`queuemind/intelligence/risk_detector.py`): Independently detects structured `RiskType` signals (`ELECTRICAL_HAZARD`, `FIRE_HAZARD`, `PHYSICAL_INJURY`, `PRODUCT_SAFETY`, `LEGAL_EXPOSURE`, `SUSPECTED_FRAUD`, `FINANCIAL_DISPUTE`, `PUBLIC_REPUTATION`, `REPEATED_UNRESOLVED_COMPLAINT`, `DELIVERY_DELAY`, `PRODUCT_FAILURE`), tracks missing information, and attributes evidence sources (`customer_message`, `company_record`, `attachment_metadata`, `system_inference`).
3. **Priority Engine** (`queuemind/intelligence/priority_engine.py`):
   - **Hard Overrides** (applied before scoring, independent of sentiment or follower count):
     - `P0_CRITICAL`: Any electrical, fire, physical injury, or product safety hazard.
     - `P1_HIGH`: Formal legal exposure (legal notice / law firm / court notice) or suspected staff fraud.
   - **Configurable Weighted Scoring** (`queuemind/intelligence/constants.py`):
     `0.30 * Risk Severity + 0.25 * Customer Impact + 0.20 * Time Sensitivity + 0.15 * Unresolved History + 0.10 * Public Exposure` (0–100, mapped to `P1_HIGH` ≥80, `P2_ELEVATED` 60–79, `P3_NORMAL` 30–59, `P4_LOW` <30).
4. **Decision Explainer** (`queuemind/intelligence/decision_explainer.py`): Generates a structured `CaseAssessmentResult` with applied overrides, score breakdown, sourced evidence, missing information, and human-review flags.
5. **Assessment Service** (`queuemind/intelligence/assessment_service.py`): Exposes `assess_case(session, case_id)` and `assess_all_cases(session)` to evaluate consolidated cases, persist `RiskAssessment` + `AuditLog` rows (skipping duplicate unchanged assessments), and update case metadata without mutating historical messages.

### Running the Intelligence Engine & Benchmark

```bash
# Assess all seeded cases in Python
.venv/bin/python -c "from queuemind.db.session import get_session_factory; from queuemind.intelligence import assess_all_cases; s = get_session_factory()(); print([(a.priority.value, a.case_id) for a in assess_all_cases(s)])"

# Run full test suite (Phase 1 + Phase 2 + FastAPI + Benchmark + Adversarial)
.venv/bin/pytest -v
.venv/bin/ruff check .
```

---

## Vercel Eve Agent + FastAPI Backend

QueueMind combines a **Vercel Eve** TypeScript agent runtime (`agent/`) with a **FastAPI** persistence and deterministic intelligence backend (`queuemind/api/`):

```text
User / Operator
      │
      ▼
Vercel Eve Runtime (agent/)
  ├── agent/agent.ts               (QueueMind Operations Agent + HITL approval gate)
  ├── agent/instructions.md        (Safety, evidence, & refusal guardrails)
  ├── agent/tools/*.ts             (Typed defineTool + Zod wrappers over HTTP)
  ├── agent/subagents/
  │     ├── safety_risk_specialist/
  │     └── case_investigation_specialist/
  └── evals/*.eval.ts              (Official Eve evaluations against live FastAPI)
      │  HTTP + Zod validation (QUEUEMIND_API_URL)
      ▼
FastAPI Backend (queuemind/api/main.py)
  ├── Intelligence Engine (queuemind/intelligence/)
  └── SQLAlchemy 2.x + SQLite / PostgreSQL (queuemind/db/)
```

### FastAPI Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Backend and database health check |
| `GET` | `/cases` | List cases (`priority`, `status`, `category`, `assigned_team` filters) |
| `GET` | `/cases/{id}` | Full case detail (customer, messages, assessments, approvals) |
| `GET` | `/cases/{id}/messages` | Chronological conversation history |
| `POST` | `/cases/{id}/assess` | Run deterministic intelligence assessment & persist |
| `GET` | `/cases/{id}/assessments` | Assessment history for a case |
| `GET` | `/queue` | Prioritised complaint queue (`P0_CRITICAL` → `P4_LOW`) |
| `GET` | `/analytics/summary` | Counts grouped by priority, category, status, and human review |
| `POST` | `/cases/{id}/approvals` | Persist a `PENDING` HITL approval request |
| `GET` | `/cases/{id}/approvals` | List approval requests for a case |
| `POST` | `/approvals/{id}/decision` | Record `APPROVED` / `REJECTED` decision & audit log |

### Eve Tools (`agent/agent/tools/`)

- `list_cases` — Filter and list cases from `/cases`.
- `get_case_details` — Retrieve customer, chronological messages, assessments, and approvals from `/cases/{id}`.
- `assess_case` — Trigger deterministic intelligence assessment via `POST /cases/{id}/assess`.
- `get_priority_queue` — Retrieve prioritised queue from `/queue`.
- `get_case_history` — Retrieve chronological cross-channel history from `/cases/{id}/messages`.
- `get_queue_summary` — Retrieve queue statistics from `/analytics/summary`.
- `request_action_approval` — HITL-gated (`approval: always()`) tool that pauses for human confirmation before recording a `PENDING` approval in FastAPI; never executes refunds, cancellations, or public replies directly.

### Running FastAPI & Eve Locally

Requires **Node.js 24+** (`nvm use 24`) for `eve@1.11.0` and Python 3.12+ (`.venv`).

```bash
# 1. Start the FastAPI backend (Terminal 1)
.venv/bin/python -m scripts.init_db
.venv/bin/python -m scripts.seed
.venv/bin/uvicorn queuemind.api.main:app --reload

# 2. Configure Eve environment variables (see .env.example and agent/.env.example)
# QUEUEMIND_API_URL=http://127.0.0.1:8000
# QUEUEMIND_LLM_PROVIDER=openrouter | gateway   (defaults to gateway -> openai/gpt-6-luna-fast)
# QUEUEMIND_AGENT_MODEL=<model-id>              (required for openrouter; gateway defaults to openai/gpt-6-luna-fast)
# QUEUEMIND_MODEL_CONTEXT_WINDOW=<positive-int> (required for openrouter; sourced from https://openrouter.ai/models)
# QUEUEMIND_MODEL_CONTEXT_WINDOWS='{"model-id":128000}' (optional per-model JSON map)
# OPENROUTER_API_KEY=<secret>                   (required for openrouter; set in agent/.env.local)
# QUEUEMIND_USE_MOCK_MODEL=1                    (forces offline mock-model driver for evals)

# 3. Validate, test, build, and run Eve (Terminal 2, inside agent/)
cd agent
npm run typecheck
npm test
npx eve info --json
npx eve build --skip-sandbox-prewarm
npm run dev                    # Interactive Eve REPL

# 4. Run Eve evaluations (starts an isolated FastAPI + SQLite test server automatically)
cd agent
QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --verbose
```
