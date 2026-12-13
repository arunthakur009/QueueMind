# QueueMind Operator Dashboard (`web/`)

The QueueMind Operator Dashboard is a **Next.js `16.5.1` (App Router)**, **React `19.3.1`**, **TypeScript `5.8.3`**, and **Tailwind CSS `4.1.11`** web application providing a secure Backend-for-Frontend (BFF) and operator UI.

For system-wide setup and architecture, see the [Root README](../README.md) and [Operator Dashboard Architecture](../docs/architecture/dashboard.md).

## Pages (`src/app/`)

- `/login`: Operator sign-in (`POST /api/auth/login`) with optional tenant slug.
- `/`: Priority-ordered complaint queue (`P0_CRITICAL`–`P4_LOW`), KPI strip, URL-synced filters, search debounce, and P0 safety highlighting.
- `/cases/[caseRef]`: Consolidated case workspace with customer verification status, chronological messages, deterministic risk breakdown, read-only order/refund/installation/service-history verification panels, evidence-grounded response drafting & simulated delivery controls, assignment, optimistic-locked status updates, approval decisions/mock executions, and case audit timeline.
- `/assistant`: Native `useEveAgent` (`eve/react`) streaming copilot with session continuity (`sessionStorage` cursor only, never JWTs) and interactive Eve HITL confirmation cards.
- `/audit` (`ops_lead`, `admin`): Global server-paginated audit explorer (`GET /audit/logs`) and cryptographic hash-chain verifier (`GET /audit/verify`).
- `/admin` (`admin`): Tenant operator directory (`GET /users`) and user provisioning (`POST /users`).
- `/approvals`: Placeholder page listing backend approval endpoints (interactive approvals and mock execution currently live in `/cases/[caseRef]`).

## BFF Authentication, Cookies & CSRF (`src/app/api/`, `src/lib/`)

- **Server-side JWT cookies:** `POST /api/auth/login` exchanges credentials with FastAPI `POST /auth/token`, sets `qm_session` (`HttpOnly`, `SameSite=Lax`, `Secure` in production unless `QUEUEMIND_COOKIE_SECURE=false`), and omits `access_token` from browser JSON.
- **CSRF protection:** Mutating BFF calls verify `Origin`/`Referer` against `QUEUEMIND_WEB_ORIGIN` and enforce double-submit `X-CSRF-Token` matching `qm_csrf` (`src/lib/csrf.ts`).
- **Restricted Upstream Proxies:** `/api/backend/[...path]` and `/api/eve/[...path]` inject `Authorization: Bearer <jwt>` server-side, reject path traversal encodings, enforce strict route allowlists (`src/lib/proxy-allowlist.ts`), and stream Eve NDJSON responses without buffering.

## Development, Testing & Build

```bash
npm ci
cp .env.example .env.local
npm run dev
```

Verify types, linting, mocked component/BFF tests (Vitest + jsdom), and production standalone build:

```bash
npm run typecheck
npm run lint
npm test
npm run build
```

See [Testing Guide](../docs/development/testing.md) and [API Reference](../docs/reference/api.md) for full details.
