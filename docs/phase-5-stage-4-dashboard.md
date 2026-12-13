# QueueMind Phase 5 — Stage 4: Queue Management & Case Workspace

**Branch:** `feat/phase-5-operator-dashboard`  
**Scope:** Operational Queue Dashboard (`/`), Case Workspace (`/cases/[caseRef]`), typed BFF clients, case-reference BFF allowlist support, and Stage 4 unit/integration tests. All changes remain uncommitted per review gate.

---

## 1. Implemented Pages & Components

- **Queue Dashboard (`web/src/app/(dashboard)/page.tsx` + `web/src/components/queue/`):**
  - [QueueDashboard.tsx](file:///home/arunthakur/QueueMind/web/src/components/queue/QueueDashboard.tsx) — Coordinates URL search parameter synchronization (`search`, `priority`, `status`, `category`, `page`, `pageSize`), 300ms search debounce, `AbortController` request cancellation on unmount/filter changes, BFF fetches for queue items + summary, recoverable error banners, and pagination.
  - [QueueHeader.tsx](file:///home/arunthakur/QueueMind/web/src/components/queue/QueueHeader.tsx) — Displays queue title, matching case count, tenant open cases, critical/high (`P0 + P1`) counts, pending approvals from `GET /analytics/summary`, refresh button, and last refreshed UTC timestamp.
  - [QueueFilters.tsx](file:///home/arunthakur/QueueMind/web/src/components/queue/QueueFilters.tsx) — Search input, priority/status/category selects, clear-all-filters trigger, and live filtering indicator.
  - [QueueTable.tsx](file:///home/arunthakur/QueueMind/web/src/components/queue/QueueTable.tsx) — Table rendering Case Ref (with linked message count), Priority badge, Customer, Subject + latest customer request, Category, Status, Risk flags + human review indicator, Assigned Team, Assigned Operator, and Updated timestamp; prominent P0 safety banner and row accenting; loading skeleton, empty state, and pagination bar.

- **Case Workspace (`web/src/app/(dashboard)/cases/[caseRef]/page.tsx` + `web/src/components/cases/`):**
  - [CaseWorkspace.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/CaseWorkspace.tsx) — Fetches `GET /api/backend/cases/{caseRef}`, `/executions`, `/audit`, and (when role permits) `/users?is_active=true&limit=200`, supports safe `?from=` Back-to-Queue filter restoration, cancellation, and refresh after mutations.
  - [CaseHeader.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/CaseHeader.tsx) — Case reference, title, authoritative priority/status/category badges, timestamps, assigned team/operator, and Back-to-Queue link.
  - [CaseOverview.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/CaseOverview.tsx) — Description, highlighted `latest_customer_request`, nullable `order_reference` and `product_name`, message count, and received/resolved timestamps.
  - [CustomerPanel.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/CustomerPanel.tsx) — Customer display name, nullable contact info, and `CustomerIdentityRead` list explicitly distinguishing **Verified** vs **Unverified** channel identities.
  - [ConversationTimeline.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/ConversationTimeline.tsx) — Chronological (`received_at` ascending) messages showing channel, sender, relationship type (`PRIMARY`, `FOLLOW_UP`, etc.), preserved `raw_text`, safe metadata, and attachments with explicit notice (`Document content has not been extracted — attachment metadata only.`) when extracted text is absent.
  - [RiskAssessmentPanel.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/RiskAssessmentPanel.tsx) — Latest persisted `RiskAssessmentRead`, P0 safety override alert, risk signals, source-attributed evidence, missing information, confidence, risk score, explanation, and `Re-run Assessment` (`POST /api/backend/cases/{caseRef}/assess`).
  - [AssignmentPanel.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/AssignmentPanel.tsx) — Support team (`SupportTeam`) and tenant active operator (`GET /users`) selectors submitting `POST /cases/{caseRef}/assign` with CSRF protection, disabled for `support_agent`, and preserving FastAPI `403` errors.
  - [CaseStatusControl.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/CaseStatusControl.tsx) — Transition selector mirroring FastAPI's workflow states, `expected_status` optimistic concurrency check, required reason enforcement for resolving/closing `P0_CRITICAL`, `P1_HIGH`, or `ESCALATED` cases, `409 Conflict` stale-state reload banner, and `403` error surfacing.
  - [ApprovalPanel.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/ApprovalPanel.tsx) — Displays `ApprovalRead` entries paired with `ExternalActionExecutionRead` records, prevents self-approval in UI (`operatorUsername === requested_by`), hides/restricts Approve/Reject/Execute controls for unauthorized roles, never auto-executes, and passes generated `Idempotency-Key` + `X-CSRF-Token` on explicit execution.
  - [CaseAuditTimeline.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/CaseAuditTimeline.tsx) — Hash-chained audit timeline from `GET /cases/{caseRef}/audit` with defensive client-side masking for sensitive detail keys.
  - [CaseWorkspaceSkeleton.tsx](file:///home/arunthakur/QueueMind/web/src/components/cases/CaseWorkspaceSkeleton.tsx) — Loading state placeholder.

- **Supporting Foundation Updates:**
  - [proxy-allowlist.ts](file:///home/arunthakur/QueueMind/web/src/lib/proxy-allowlist.ts) — Extended `/cases/{case_id}/...` route patterns cleanly to permit safe `case_reference` strings (e.g., `CASE-0003`) alongside UUIDs, matching FastAPI `_resolve_case`.
  - [types.ts](file:///home/arunthakur/QueueMind/web/src/lib/types.ts), [badges.ts](file:///home/arunthakur/QueueMind/web/src/lib/badges.ts), [client-api.ts](file:///home/arunthakur/QueueMind/web/src/lib/client-api.ts), [OperatorContext.tsx](file:///home/arunthakur/QueueMind/web/src/components/OperatorContext.tsx), and [AppShell.tsx](file:///home/arunthakur/QueueMind/web/src/components/AppShell.tsx).

---

## 2. Backend Endpoints & Actual Contracts Consumed (All via `/api/backend/*`)

| BFF Route | FastAPI Target | Request / Query | Actual Response Contract |
|---|---|---|---|
| `GET /api/backend/queue` | `GET /queue` | `priority?`, `status?`, `category?`, `search?` | `QueueItemResponse[]` (`case`, `customer_name`, `message_count`, `latest_assessment`) |
| `GET /api/backend/analytics/summary` | `GET /analytics/summary` | None | `QueueSummaryResponse` (`total_cases`, `total_messages`, `by_priority`, `by_category`, `by_status`, `requires_human_review_count`, `pending_approvals_count`) |
| `GET /api/backend/cases/{caseRef}` | `GET /cases/{case_id}` | Path UUID or `case_reference` | `CaseDetailResponse` (`case`, `customer`, `messages`, `assessments`, `approvals`) |
| `GET /api/backend/cases/{caseRef}/executions` | `GET /cases/{case_id}/executions` | Path UUID or `case_reference` | `ExternalActionExecutionRead[]` |
| `GET /api/backend/cases/{caseRef}/audit` | `GET /cases/{case_id}/audit` | Path UUID or `case_reference` | `AuditLogDetailRead[]` |
| `GET /api/backend/users` | `GET /users` | `is_active?`, `limit?`, `offset?` | `UserRead[]` (`support_manager` / `ops_lead` / `admin` only) |
| `POST /api/backend/cases/{caseRef}/assess` | `POST /cases/{case_id}/assess` | `{}` + `X-CSRF-Token` | `AssessCaseResponse` (`case`, `assessment`, `category`, `applied_override`, `score_breakdown`) |
| `POST /api/backend/cases/{caseRef}/assign` | `POST /cases/{case_id}/assign` | `{ assigned_team?, assigned_agent? }` + `X-CSRF-Token` | `CaseRead` (`403` for `support_agent`, `409` if `CLOSED`) |
| `POST /api/backend/cases/{caseRef}/status` | `POST /cases/{case_id}/status` | `{ status, reason?, expected_status? }` + `X-CSRF-Token` | `CaseRead` (`409` stale/invalid transition, `403` P0/P1/escalated close by agent, `400` missing reason) |
| `POST /api/backend/approvals/{id}/decision` | `POST /approvals/{approval_id}/decision` | `{ decision, reviewer_comment? }` + `X-CSRF-Token` | `ApprovalRead` (`403` unauthorized/self-approval, `409` conflict, `410` expired) |
| `POST /api/backend/approvals/{id}/execute` | `POST /approvals/{approval_id}/execute` | `{ timeout_seconds }` + `Idempotency-Key` + `X-CSRF-Token` | `ExternalActionExecutionRead` |

---

## 3. Queue Filter, Workspace & RBAC Behavior

- **Queue Filtering & Summary Honesty:** Search input debounces (`300ms`) and syncs with URL query parameters (`search`, `priority`, `status`, `category`, `page`, `pageSize`). Total matching cases reflects the backend's filtered `GET /queue` result length; tenant-wide open and P0/P1 counts come exclusively from `GET /analytics/summary` and render `"Unavailable"` if the summary request fails rather than extrapolating from a single page slice.
- **Priority & Intelligence Authority:** The frontend never alters priority, risk score, or explanations. `P0_CRITICAL` cases show an unmistakable safety banner and red left border accent even under active filters.
- **Assignment, Status & Approvals RBAC:** UI visibility/disabled controls follow operator role (`support_agent` vs `support_manager` / `ops_lead` / `admin`), while FastAPI remains the sole authority (`403`, `409`, `410` errors are surfaced verbatim without pretending mutations succeeded). `expected_status` prevents silent overwrites on concurrent updates.

---

## 4. Backend API Gaps Observed

1. **`GET /queue` pagination:** FastAPI `GET /queue` currently returns a flat `list[QueueItemResponse]` with no `limit` / `offset` parameters or total-count envelope. Stage 4 applies client-side pagination over the complete filtered backend result set without inventing an unbacked API contract.
2. **`GET /cases/{case_id}/approvals` execution linkage:** `ApprovalRead` inside `CaseDetailResponse` does not embed `execution`, so `CaseWorkspace` fetches `GET /cases/{case_id}/executions` alongside case details and joins executions by `approval_id`.
3. **`GET /users` access for `support_agent`:** FastAPI restricts `GET /users` to `ApproverPrincipal` (`support_manager`, `ops_lead`, `admin`), returning `403` to `support_agent`. Accordingly, `CaseWorkspace` skips requesting `/users` for `support_agent` and disables assignment controls cleanly.

---

## 5. Deferred Blocker & Known Limitations

- **Deferred `POST /auth/token` HTTP 503 Blocker:** Manual testing in Stage 3 observed `POST /auth/token` returning HTTP `503` while `/health` returned `200`. Investigating and resolving that live runtime blocker remains explicitly deferred per Stage 4 instructions. All Stage 4 Vitest UI/BFF tests ran against mocked `/api/backend/*` fixtures (`29/29` passed) rather than a live logged-in browser session against FastAPI.
- **Stage 5 Scope Deferred:** Eve Assistant chat UI (`/assistant`), Approvals Inbox screen (`/approvals`), Global Audit Log Explorer (`/audit`), and Admin User Provisioning screen (`/admin`) remain Stage 3 placeholders.

---

## 6. Verification Summary

Observed results run after final Stage 4 code edits (Node `v24.24.0` via `nvm use 24`):

- **Next.js Typecheck (`cd web && npm run typecheck`):** Passed (`0` errors).
- **Next.js ESLint (`cd web && npm run lint`):** Passed (`0` errors, `0` warnings).
- **Next.js Vitest Suite (`cd web && npm test`):** **5 files passed, 29 tests passed (`0` failed)**:
  - `tests/auth.test.ts`: `8/8` passed
  - `tests/proxy-security.test.ts`: `9/9` passed (includes Stage 4 human-readable `CASE-0003` allowlist routing)
  - `tests/ui-shell.test.tsx`: `2/2` passed
  - `tests/queue-dashboard.test.tsx`: `4/4` passed
  - `tests/case-workspace.test.tsx`: `6/6` passed
- **Next.js Production Build (`cd web && npm run build`):** Passed (`next build`, Next.js `16.5.1` Turbopack standalone output, including `/` and `/cases/[caseRef]`).
- **Python Backend Regression (`.venv/bin/pytest -q && .venv/bin/ruff check .`):** **82 passed** (`27.79s`), Ruff `All checks passed!`.
- **Eve Agent Regression (`cd agent && npm run typecheck && npm test && EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --exclude-tag live`):** `tsc` passed, **22/22** unit/security tests passed, **5/5** mock evaluation suites (**43/43** gates) passed.
