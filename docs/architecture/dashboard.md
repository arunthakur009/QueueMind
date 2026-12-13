# Operator Dashboard & BFF Architecture

The operator UI under `web/` is built with **Next.js `16.5.1` (App Router)**, **React `19.3.1`**, **TypeScript `5.8.3`**, and **Tailwind CSS `4.1.11`**.

## Design Principles

- **Backend as Single Source of Truth:** The dashboard never computes complaint categories, priorities, risk scores, or approval eligibility independently; FastAPI responses are rendered directly.
- **Same-Origin Backend-for-Frontend (BFF):** Browser JavaScript never receives the FastAPI JWT, never stores tokens in `localStorage`/`sessionStorage`, and never calls internal backend/Eve hostnames directly.
- **Explicit Mock-Execution Indicators:** Execution UI and receipts explicitly disclose that external adapters run in non-executing mock mode (`real_side_effect === false`).

## Application Routes (`web/src/app/`)

| Route | Component(s) | Status & Access | Purpose |
| --- | --- | --- | --- |
| `/login` | `LoginForm` | Public | Authenticates via `POST /api/auth/login` with optional tenant slug (defaults to `default`). Redirects to `/` when already signed in. |
| `/` | `QueueDashboard`, `QueueHeader`, `QueueFilters`, `QueueTable` | Authenticated (all roles) | Priority-ordered queue (`P0`–`P4`), KPI summary (`GET /analytics/summary`), URL-synchronized filters (`priority`, `status`, `category`, `search` with 300ms debounce), client-side pagination over filtered backend results, and P0 safety highlighting. |
| `/cases/[caseRef]` | `CaseWorkspace`, `CaseHeader`, `CaseOverview`, `CustomerPanel`, `ConversationTimeline`, `RiskAssessmentPanel`, `ResponseDraftWorkspace`, `AssignmentPanel`, `CaseStatusControl`, `ApprovalPanel`, `CaseAuditTimeline` | Authenticated (all roles; mutations RBAC-gated) | Full case workspace: verified vs unverified identities, chronological messages, attachment metadata notice, assessment explanation & re-run, read-only verification checks, evidence-grounded response drafting/editing/approval/simulated delivery, team/operator assignment, optimistic-locked status updates, approvals & mock adapter execution, and case audit timeline. |
| `/assistant` | `AssistantWorkspace`, `AssistantSessionPane` | Authenticated (all roles) | Native `eve/react` (`useEveAgent`) streaming copilot targeting `/api/eve/v1/*`, tool activity badges, session cursor persistence (`qm_eve_session:<tenant_id>:<user_id>` in `sessionStorage` containing only `{ sessionId, streamIndex }`), and Eve HITL confirmation cards. |
| `/audit` | `AuditExplorer` | `ops_lead`, `admin` | Server-paginated global audit explorer (`GET /audit/logs`) and cryptographic chain verification (`GET /audit/verify`). |
| `/admin` | `AdminOperatorManager` | `admin` | Tenant user directory (`GET /users`) and operator provisioning (`POST /users`). |
| `/approvals` | `PlaceholderScreen` | Authenticated (all roles) | Placeholder screen listing `/approvals` backend endpoints; cross-case approval workflow actions are currently executed from `/cases/[caseRef]` via `ApprovalPanel`. |

## BFF Route Handlers (`web/src/app/api/`)

| Handler | Upstream Target | Security Controls |
| --- | --- | --- |
| `POST /api/auth/login` | `POST /auth/token` | Validates `Origin`/`Referer`, sets `HttpOnly` `SameSite=Lax` `qm_session` cookie + readable `qm_csrf` token, strips `access_token` from response JSON. |
| `GET /api/auth/me` | `GET /auth/me` | Reads `qm_session`; clears stale/rejected cookies (`401`). |
| `POST /api/auth/logout` | Local cookie clear | Validates `Origin` + `X-CSRF-Token` when session exists; expires `qm_session` and `qm_csrf`. |
| `/api/backend/[...path]` | `QUEUEMIND_API_URL` | Requires valid `qm_session`, CSRF check on mutations, path traversal rejection (`..`, `%2e`, `%2f`, `%5c`), strict allowlist (`matchBackendProxyRoute` in `proxy-allowlist.ts`), `AbortSignal.timeout`. |
| `/api/eve/[...path]` | `QUEUEMIND_EVE_URL` | Same session, CSRF, and path allowlist (`v1/health`, `v1/info`, `v1/session/*`); passes unbuffered NDJSON/SSE streams verbatim (`duplex: "half"`). |
