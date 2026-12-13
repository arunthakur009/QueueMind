# QueueMind Phase 5 — Stage 3: Next.js Operator Dashboard Scaffold & BFF Authentication

**Branch:** `feat/phase-5-operator-dashboard`  
**Scope:** Stage 3 foundation only (`web/` Next.js App Router scaffold, server-side BFF authentication with HttpOnly cookies, restricted FastAPI proxy, unbuffered Eve streaming proxy, authenticated application shell, navigation placeholders, Docker packaging manifest, and Stage 3 security tests).

---

## 1. Frontend Structure

```text
web/
├── Dockerfile
├── .env.example
├── eslint.config.mjs
├── next.config.ts
├── package.json
├── postcss.config.mjs
├── tsconfig.json
├── vitest.config.ts
├── public/.gitkeep
├── src/
│   ├── app/
│   │   ├── globals.css
│   │   ├── layout.tsx
│   │   ├── login/page.tsx                 # Unauthenticated sign-in page (redirects to / if signed in)
│   │   ├── (dashboard)/
│   │   │   ├── layout.tsx                 # SSR auth guard via FastAPI /auth/me -> AppShell
│   │   │   ├── page.tsx                   # Queue placeholder (/)
│   │   │   ├── approvals/page.tsx         # Approvals placeholder (/approvals)
│   │   │   ├── assistant/page.tsx         # Eve Assistant placeholder (/assistant)
│   │   │   ├── audit/page.tsx             # Audit Ledger placeholder (/audit)
│   │   │   └── admin/page.tsx             # Admin Operator Directory placeholder (/admin)
│   │   └── api/
│   │       ├── auth/login/route.ts        # POST login -> FastAPI /auth/token -> HttpOnly cookie
│   │       ├── auth/me/route.ts           # GET current operator -> FastAPI /auth/me
│   │       ├── auth/logout/route.ts       # POST CSRF-checked logout -> clear cookies
│   │       ├── backend/[...path]/route.ts # Allowlisted FastAPI BFF proxy
│   │       └── eve/[...path]/route.ts     # Allowlisted unbuffered Eve streaming proxy
│   ├── components/
│   │   ├── AppShell.tsx                   # Sidebar, header, operator/role/tenant badge, health check, logout
│   │   ├── LoginForm.tsx                  # Client login form (zero browser token storage)
│   │   └── PlaceholderScreen.tsx          # Stage 3 scaffold readiness view
│   └── lib/
│       ├── client-api.ts                  # Client fetch wrappers attaching X-CSRF-Token from qm_csrf
│       ├── config.ts                      # Server-only upstream URLs, timeouts, cookie/origin config
│       ├── csrf.ts                        # Origin/Referer + double-submit X-CSRF-Token validation
│       ├── navigation.ts                  # Role-aware UX sidebar visibility helpers
│       ├── proxy-allowlist.ts             # Strict path sanitation, allowlists, method guards
│       ├── proxy-http.ts                  # Shared BFF proxy execution, error mapping, streaming pass-through
│       ├── server-auth.ts                 # SSR cookie -> FastAPI /auth/me helper
│       ├── session.ts                     # Cookie read/write/clear & JWT exp inspection
│       └── types.ts                       # Operator, login, user, and health types
└── tests/
    ├── setup.ts
    ├── helpers.ts
    ├── auth.test.ts
    ├── proxy-security.test.ts
    └── ui-shell.test.tsx
```

---

## 2. Authentication Sequence

1. Operator opens `/login`. SSR `getServerOperatorPrincipal()` checks `qm_session`; if an active session already validates against FastAPI `GET /auth/me`, `/login` redirects to `/`.
2. Submitting `<LoginForm />` sends `{ username, password, tenant_slug? }` over same-origin `POST /api/auth/login`.
3. `POST /api/auth/login` validates `Origin`/`Referer`, calls FastAPI `POST /auth/token`, verifies `{ access_token, expires_in, user }`, generates a 32-byte hex CSRF token, sets `qm_session` (`HttpOnly`) and `qm_csrf` cookies, and responds with `{ authenticated: true, user }` **without** including `access_token` in the JSON payload.
4. Navigating to `/` or any route under `(dashboard)/` invokes `requireAuthenticatedOperator()` on the server, reading `qm_session` and calling FastAPI `GET /auth/me`. Invalid, missing, or expired sessions redirect to `/login`.
5. Client components fetch `/api/auth/me` or `/api/backend/*` without ever touching the FastAPI JWT, `localStorage`, `sessionStorage`, or URL query strings.
6. Logout (`POST /api/auth/logout`) validates `Origin` and `X-CSRF-Token` (when an active session cookie exists) and expires both `qm_session` and `qm_csrf`.

---

## 3. Cookie Configuration

| Cookie | Value | HttpOnly | Secure | SameSite | Path | Max-Age |
|---|---|---|---|---|---|---|
| `qm_session` | FastAPI HS256 JWT | `true` | `true` in production (or `QUEUEMIND_COOKIE_SECURE=true`) | `lax` | `/` | `min(expires_in, jwt.exp - now)` |
| `qm_csrf` | Random 64-hex CSRF token | `false` | `true` in production (or `QUEUEMIND_COOKIE_SECURE=true`) | `lax` | `/` | Aligned with `qm_session` |

- `qm_session` has no `Domain` attribute (host-only cookie).
- Stale or expired `qm_session` cookies detected locally (`exp <= now`) or rejected with HTTP `401` by FastAPI/Eve trigger immediate clearing of both `qm_session` and `qm_csrf` (`Max-Age=0`).
- Upstream HTTP `403` RBAC denials preserve the session cookie so the operator remains authenticated.

---

## 4. BFF Routing (`/api/backend/[...path]`)

Every request under `/api/backend/[...path]` passes through `proxyBackendRequest`:

1. **Session check:** Requires non-expired `qm_session` (`401` if absent or expired).
2. **CSRF check:** For mutating requests, requires matching `Origin` and `X-CSRF-Token` (`403` on failure).
3. **Path sanitation:** Rejects `..`, `.`, `\`, `%2e`, `%2f`, `%5c`, null bytes, and control characters (`400`).
4. **Explicit method + path allowlist (`matchBackendProxyRoute`):**
   - `GET`: `/health`, `/ready`, `/auth/me`, `/queue`, `/cases`, `/cases/:uuid`, `/cases/:uuid/messages`, `/cases/:uuid/assessments`, `/cases/:uuid/approvals`, `/cases/:uuid/executions`, `/cases/:uuid/audit`, `/approvals`, `/analytics/summary`, `/audit/verify`, `/audit/logs`, `/users`
   - `POST`: `/cases/:uuid/assess`, `/cases/:uuid/assign`, `/cases/:uuid/status`, `/cases/:uuid/approvals`, `/approvals/:uuid/decision`, `/approvals/:uuid/execute`, `/users`
   - Disallowed paths (including `/auth/token`, `/docs`, `/openapi.json`, arbitrary paths) return `403`; disallowed HTTP methods on valid paths return `405`.
5. **Credential & header forwarding:** Injects `Authorization: Bearer <jwt>` server-side from `qm_session`, preserves `X-Correlation-ID` (or generates a UUID) and valid `Idempotency-Key`, and strips browser `Cookie` headers.
6. **Timeouts & status handling:** Uses `AbortSignal.timeout(QUEUEMIND_BACKEND_TIMEOUT_MS)` combined with `request.signal`; upstream `401`, `403`, `404`, `409`, `410`, `413`, `422`, `429`, and `503` statuses are preserved without exposing `QUEUEMIND_API_URL` or internal hostnames (`504` on timeout, `503` on network failure).

---

## 5. CSRF Protections

- **Same-Origin Check:** All state-changing routes (`POST`, `PUT`, `PATCH`, `DELETE`) verify `Origin` (falling back to `Referer` origin when `Origin` is absent) against `QUEUEMIND_WEB_ORIGIN` (or the request's host/origin when unset in local dev). Foreign or missing origins return HTTP `403`.
- **Double-Submit Token:** Cookie-authenticated mutations (`/api/auth/logout`, `/api/backend/*`, `/api/eve/*`) additionally require the client `X-CSRF-Token` header to match the `qm_csrf` cookie via constant-time `crypto.timingSafeEqual`.

---

## 6. Eve Streaming Proxy (`/api/eve/[...path]`)

Eve's React client (`useEveAgent({ baseUrl: "/api", headers: ... })`) sends requests to `/api/eve/v1/*`, which hit `web/src/app/api/eve/[...path]/route.ts` with `path = ["v1", ...]`.

- **Allowlisted Eve `v1` routes (`matchEveProxyRoute`):**
  - `GET`/`HEAD` `v1/health` -> `/eve/v1/health`
  - `GET` `v1/info` -> `/eve/v1/info`
  - `POST` `v1/session` -> `/eve/v1/session`
  - `POST` `v1/session/:sessionId` -> `/eve/v1/session/:sessionId`
  - `POST` `v1/session/:sessionId/{cancel,compact,clear,end,reset}` -> `/eve/v1/session/:sessionId/...`
  - `GET` `v1/session/:sessionId/stream` -> `/eve/v1/session/:sessionId/stream` (streaming)
  - `GET` `v1/session/:sessionId/descendants/stream` -> `/eve/v1/session/:sessionId/descendants/stream` (streaming)
  - `GET` `v1/session/:parentSessionId/subagents/:callId/:childSessionId/stream` -> `/eve/v1/session/.../stream` (streaming)
- Blocks `/eve/v1/dev/*`, `/eve/v1/connections/*`, `/eve/v1/callback/*`, traversal, and unpermitted methods (`403`/`405`).
- Forwards the authenticated operator's `Authorization: Bearer <jwt>`, `X-Correlation-ID`, and `Last-Event-ID` directly to `QUEUEMIND_EVE_URL`, never injecting static service credentials or unsigned identity headers.
- Streaming endpoints pass `upstreamResponse.body` straight through into `new Response(upstreamResponse.body, ...)` without buffering, setting `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`, and preserving `Content-Type` while tying `request.signal` abort cancellation cleanly to the upstream fetch controller.

---

## 7. Environment Variables (`web/.env.example` & `.env.example`)

All upstream service variables are server-only (no `NEXT_PUBLIC_*` prefix):

- `QUEUEMIND_API_URL` (default `http://127.0.0.1:8000`; `http://backend:8000` in Docker Compose)
- `QUEUEMIND_EVE_URL` (default `http://127.0.0.1:4274`; `http://agent:4274` in Docker Compose)
- `QUEUEMIND_WEB_ORIGIN` (comma-separated trusted browser origins, e.g. `http://localhost:3000`)
- `QUEUEMIND_COOKIE_SECURE` (`true` for HTTPS production deployments, `false` for local HTTP dev)
- `QUEUEMIND_BACKEND_TIMEOUT_MS` (default `10000`, bounded `500..120000`)
- `QUEUEMIND_EVE_TIMEOUT_MS` (default `30000`, bounded `500..300000` for initial connect)

---

## 8. Tests & Verification Results

Observed verification results after the final code edit (with Node `v24.24.0` via `nvm use 24`):

- **Next.js Typecheck (`cd web && npm run typecheck`):** Passed (`0` errors).
- **Next.js ESLint (`cd web && npm run lint`):** Passed (`0` errors/warnings).
- **Next.js BFF, Cookie, CSRF, Proxy & UI Shell Unit/Security Tests (`cd web && npm test`):** `3` test files, `18 passed` (`tests/auth.test.ts` 8 passed, `tests/proxy-security.test.ts` 8 passed, `tests/ui-shell.test.tsx` 2 passed):
  - Login sets `HttpOnly`, `SameSite=Lax`, `Path=/`, aligned `Max-Age` `qm_session` + `qm_csrf`, omits `access_token` from JSON response, sets `Secure` when `QUEUEMIND_COOKIE_SECURE=true` / production.
  - Invalid credentials (`401`), foreign `Origin` (`403`), missing session cookie (`401`), locally expired JWT (`401` + cleared cookies), `/api/auth/me` verification, and CSRF-checked `/api/auth/logout` cookie clearing.
  - `/api/backend/[...path]` and `/api/eve/[...path]`: missing cookie `401`, `Authorization: Bearer` + `X-Correlation-ID` forwarding, CSRF header/origin rejection `403`, path traversal (`400`), disallowed path (`403`), disallowed method (`405`), upstream `401` cookie clearing vs `403` RBAC preservation, unavailable upstream `503` without URL leakage, unbuffered NDJSON progressive streaming + client `AbortSignal` cancellation, and concurrent two-operator JWT session isolation.
  - React `LoginForm` (no `localStorage`/`sessionStorage` writes) and `AppShell` (identity, role, tenant badge, nav visibility, health check, CSRF-tagged logout).
- **Next.js Production Build (`cd web && npm run build`):** Passed (`next build` Next.js `16.5.1` Turbopack standalone output built all routes cleanly).
- **Python Backend Regression (`pytest -q` & `ruff check .`):** `82 passed` (`46.64s`), `All checks passed!`.
- **Eve Agent Regression (`cd agent && npm run typecheck && npm test && EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --exclude-tag live`):** `tsc` passed, `22/22` tests passed, `5/5` mock evaluation suites (`43/43` gates) passed.

---

## 9. Known Limitations

- **Dashboard UI scope:** Queue table/case workspace, approvals inbox, assistant chat UI (`useEveAgent`), audit log viewer, and operator provisioning screens remain authenticated Stage 3 placeholders until Stage 4.
- **Docker build/runtime:** `web/Dockerfile` and `docker-compose.yml` updates are authored and verified statically, but no Docker daemon is installed in this workspace host, so container build and Compose execution were not run locally.
- **Role UI hiding vs enforcement:** Sidebar navigation visibility is a UX convenience only; FastAPI remains the sole authority for RBAC and tenant isolation.
