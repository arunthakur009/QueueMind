# Backend Architecture

The Python backend (`queuemind/`) is the system of record for complaint intelligence, workflow transitions, authorization, audit logging, and persistence.

## Module Layout

| Package | Responsibility |
| --- | --- |
| `queuemind/api/` | FastAPI application factory (`create_app`), middleware (correlation IDs, payload limits, rate limiting), exception handlers, and HTTP routes. |
| `queuemind/intelligence/` | Deterministic complaint classifier, risk detector, priority engine, decision explainer, intent-change guard (`intent_guard.py`), and `assess_case` persistence service. |
| `queuemind/ingestion/` | Deterministic message deduplication, verified-only identity resolution, and cross-channel case linking (`ingest_complaint_message`). |
| `queuemind/intake/` | Multi-channel adapters (`webchat.py`, `email.py`, `instagram.py`, `x_adapter.py`), cryptographic webhook verification, attachment metadata policy (`attachments.py`), and durable inbox ledger (`inbound_webhook_events`). |
| `queuemind/verification/` | Read-only backend record verification helpers comparing claims against stored order, refund, installation, and service-history records. |
| `queuemind/responses/` | Evidence-grounded response draft policy validator (`validator.py`), lifecycle & approval synchronization (`service.py`), and simulated mock delivery dispatcher (`delivery.py`). |
| `queuemind/security/` | PBKDF2-HMAC-SHA256 password hashing, HS256 JWT issuance/verification, RBAC dependencies, rate limiting, and user provisioning. |
| `queuemind/audit/` | SHA-256 hash-chained `AuditLog` writer, secret redaction, SQLAlchemy ORM mutation guards, and chain verifier. |
| `queuemind/integrations/` | Typed adapter contracts (`PaymentRefundAdapter`, `OrderManagementAdapter`, `SocialResponseAdapter`) backed strictly by non-executing mock adapters (`real_side_effect=False`). |
| `queuemind/observability/` | Structured single-line JSON logger with secret sanitization and thread-safe in-memory latency/queue metrics registry. |
| `queuemind/db/` | SQLAlchemy 2.x models, engine/pool configuration, session factories, and tenant-aware helpers. |
| `queuemind/schemas/` | Pydantic v2 validation schemas for API payloads, cases, complaints, customers, governance, responses, and risk assessments. |
| `queuemind/benchmarks/` | Labeled synthetic and regression scenarios (`SYNTHETIC_SCENARIOS`, `PHASE4_REGRESSION_SCENARIOS`) plus evaluation metrics (`evaluator.py`). |

## Deterministic Complaint Intelligence Engine

Assessments execute in pure Python via `assess_case(session, case_id)` (`queuemind/intelligence/assessment_service.py`) without calling an LLM:

1. **Chronological Consolidation:** Loads all linked `ComplaintMessage` rows ordered by `received_at`. The latest customer request informs the current primary category while preserving historical messages.
2. **Classifier (`classifier.py`):** Evaluates keywords/phrases (including Hinglish safety/fraud patterns in `rules.py`) and structured fields across all 9 `CaseCategory` values (`PRODUCT_SAFETY`, `PRODUCT_DEFECT`, `DELIVERY`, `REFUND`, `CANCELLATION`, `INSTALLATION`, `LEGAL`, `FRAUD`, `GENERAL`).
3. **Risk Detector (`risk_detector.py`):** Extracts structured `RiskType` signals independently of category (`ELECTRICAL_HAZARD`, `FIRE_HAZARD`, `PHYSICAL_INJURY`, `PRODUCT_SAFETY`, `LEGAL_EXPOSURE`, `SUSPECTED_FRAUD`, `FINANCIAL_DISPUTE`, `PUBLIC_REPUTATION`, `REPEATED_UNRESOLVED_COMPLAINT`, `DELIVERY_DELAY`, `PRODUCT_FAILURE`), records source-attributed evidence (`EvidenceSource`), lists `missing_information`, and flags `requires_human_review`.
4. **Priority Engine (`priority_engine.py`, `constants.py`):**
   - **Hard Overrides:**
     - `P0_CRITICAL`: Sparking, short-circuit, electric shock, burning smell, smoke, fire, overheating, melting, explosion risk, or burn/physical injury hazards — independent of customer politeness or anger.
     - `P1_HIGH`: Formal legal exposure (`legal notice`, `law firm`, `court notice`, `litigation`) or suspected staff fraud/bribery/unofficial cash demands.
   - **Configurable Weighted Scoring (`P2_ELEVATED`–`P4_LOW`):** Uses normalized weights summing to `1.0`:
     - `risk_severity`: `0.30`
     - `customer_impact`: `0.25`
     - `time_sensitivity`: `0.20`
     - `unresolved_history`: `0.15`
     - `public_exposure`: `0.10` (`HIGH_EXPOSURE_FOLLOWER_THRESHOLD = 10_000` on `INSTAGRAM` / `X`)
   - **Score Thresholds:** `p1_min = 80.0`, `p2_min = 60.0`, `p3_min = 30.0` (below `30.0` maps to `P4_LOW`).
5. **Decision Explainer (`decision_explainer.py`):** Produces an auditable natural-language explanation separating verified fields, unverified social identities, customer allegations, and deterministic overrides.

## Case Workflow Transitions

`POST /cases/{case_id}/status` validates transitions via `ALLOWED_CASE_STATUS_TRANSITIONS` (`queuemind/api/main.py`):

- Terminal state `CLOSED` permits **no outbound transitions** (`409 Conflict`).
- Transitioning back to `NEW` or issuing a redundant same-status transition is rejected (`409 Conflict`).
- Resolving or closing `P0_CRITICAL`, `P1_HIGH`, or `ESCALATED` cases requires `support_manager`, `ops_lead`, or `admin` and a non-empty `reason`.
- Setting `RESOLVED` or `CLOSED` populates `resolved_at` automatically; optional `expected_status` enables optimistic concurrency (`409 Conflict` on mismatch).
- Priority (`P0`–`P4`) is never modifiable through status or assignment endpoints.

## External Action Execution Boundary

`POST /approvals/{approval_id}/execute` enforces:

1. Caller role is `support_manager`, `ops_lead`, or `admin`.
2. Target approval belongs to caller's tenant and is in `ApprovalStatus.APPROVED` (`409` if `PENDING`/`REJECTED`/`CANCELLED`).
3. Mandatory `Idempotency-Key` header prevents duplicate execution (`(tenant_id, idempotency_key)` and single execution per `approval_id`).
4. Registered mock adapters (`DEFAULT_ADAPTER_REGISTRY`) always return `real_side_effect = false`.
