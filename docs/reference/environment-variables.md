# Environment Variables Reference

Every environment variable below was verified against `queuemind/config.py`, `agent/agent/lib/{auth,backend,model}.ts`, `agent/tests/python_env.ts`, `web/src/lib/config.ts`, `docker-compose.yml`, and Dockerfiles.

## 1. Backend (`queuemind/`)

| Variable | Purpose | Required | Default | Example / Notes | Sensitive |
| --- | --- | --- | --- | --- | --- |
| `QUEUEMIND_ENV` | Runtime mode (`development`, `test`, `demo`, `production`) | Optional | `development` | `production` or `demo` | No |
| `QUEUEMIND_DATABASE_URL` / `DATABASE_URL` | SQLAlchemy database DSN (`postgresql+psycopg://` or `sqlite:///`) | Required in production | `sqlite:///./queuemind.db` | `postgresql+psycopg://queuemind:<pw>@postgres:5432/queuemind` | Yes (DSN password) |
| `QUEUEMIND_SQL_ECHO` | Log SQLAlchemy SQL statements | Optional | `false` | `false` | No |
| `QUEUEMIND_DB_POOL_SIZE` | PostgreSQL pool size | Optional | `10` | `10` (`1`–`200`) | No |
| `QUEUEMIND_DB_MAX_OVERFLOW` | PostgreSQL overflow connections | Optional | `20` | `20` (`0`–`200`) | No |
| `QUEUEMIND_DB_POOL_TIMEOUT` | Seconds to wait for pooled connection | Optional | `30` | `30` (`1`–`300`) | No |
| `QUEUEMIND_DB_POOL_RECYCLE` | Connection recycle interval (seconds) | Optional | `1800` | `1800` (`60`–`86400`) | No |
| `QUEUEMIND_DB_STATEMENT_TIMEOUT_MS` | PostgreSQL statement timeout (ms) | Optional | `5000` | `5000` (`100`–`120000`) | No |
| `QUEUEMIND_AUTH_SECRET` | Shared HS256 JWT signing key (>= 32 chars in production) | **Required in production** | Ephemeral dev/test secret | Generate 32+ random bytes | **Yes** |
| `QUEUEMIND_TOKEN_TTL_SECONDS` | JWT lifetime in seconds | Optional | `3600` | `3600` (`60`–`86400`) | No |
| `QUEUEMIND_AUTH_REQUIRE_ISSUER_AUDIENCE` | Reject FastAPI JWTs missing both `iss` and `aud` | Optional | `false` | `true` (always enforced by Eve) | No |
| `QUEUEMIND_CORS_ORIGINS` | Allowed browser origins (JSON list or comma-separated) | Optional | `["http://localhost:3000"]` | `["http://localhost:3000"]` | No |
| `QUEUEMIND_MAX_REQUEST_BYTES` | Maximum HTTP request body size in bytes | Optional | `262144` | `262144` (`256 KiB`) | No |
| `QUEUEMIND_RATE_LIMIT_REQUESTS` | Max operational API requests per IP per window | Optional | `120` | `120` | No |
| `QUEUEMIND_AUTH_RATE_LIMIT_REQUESTS` | Max `/auth/token` requests per IP per window | Optional | `20` | `20` | No |
| `QUEUEMIND_RATE_LIMIT_WINDOW_SECONDS` | Rate-limit sliding window duration (seconds) | Optional | `60` | `60` | No |
| `QUEUEMIND_ALLOW_SQLITE_IN_PRODUCTION` | Escape hatch allowing SQLite in production (tests/local only) | Optional | `false` | `false` | No |
| `QUEUEMIND_ENABLE_DEMO_USERS` | Explicit opt-in gate for `scripts.seed_demo_users` in non-production/demo deployments | Optional | `false` | `true` (blocked in `production`) | No |
| `QUEUEMIND_WEBCHAT_SIGNING_SECRET` | HMAC-SHA256 key signing anonymous web chat tokens (>= 32 chars in prod/demo) | Required for anon webchat in prod/demo | Ephemeral dev/test secret | Generate 32+ random bytes | **Yes** |
| `QUEUEMIND_WEBCHAT_TOKEN_TTL_SECONDS` | Web chat session token lifetime in seconds | Optional | `86400` | `86400` (`60`–`604800`) | No |
| `QUEUEMIND_WEBCHAT_MAX_MESSAGE_CHARS` | Max characters per web chat message | Optional | `4000` | `4000` (`50`–`50000`) | No |
| `QUEUEMIND_WEBCHAT_RATE_LIMIT_REQUESTS` | Max `/intake/webchat/*` requests per client per window | Optional | `30` | `30` | No |
| `QUEUEMIND_WEBCHAT_DEFAULT_TENANT_SLUG` | Server-assigned tenant slug for anonymous web chat sessions | Optional | `default` | `default` | No |
| `QUEUEMIND_INTAKE_WEBHOOK_RATE_LIMIT_REQUESTS` | Max `/intake/webhooks/*` requests per client per window | Optional | `120` | `120` | No |
| `QUEUEMIND_EMAIL_WEBHOOK_SECRET` | HMAC-SHA256 secret verifying `X-QueueMind-Signature` on `/intake/webhooks/email` | Required for inbound email | None | Secret string | **Yes** |
| `QUEUEMIND_EMAIL_REQUIRE_AUTH_PASS` | Require aligned `spf=pass`, `dkim=pass`, `dmarc=pass` (non-forwarded, non-impersonated) to mark email senders verified | Optional | `true` | `true` | No |
| `QUEUEMIND_EMAIL_TENANT_RECIPIENT_MAP` | JSON map of `{recipient_email: tenant_slug}` | Required for inbound email | `{}` | `{"support@example.com":"default"}` | No |
| `QUEUEMIND_INSTAGRAM_APP_SECRET` | Meta App Secret verifying `X-Hub-Signature-256` | Required for live Instagram | None | Meta App Secret | **Yes** |
| `QUEUEMIND_INSTAGRAM_VERIFY_TOKEN` | Meta webhook `hub.verify_token` challenge secret | Required for live Instagram | None | Random verify token | **Yes** |
| `QUEUEMIND_INSTAGRAM_ACCOUNT_TENANT_MAP` | JSON map of `{ig_account_id: tenant_slug}` | Required for live Instagram | `{}` | `{"17841400000000000":"default"}` | No |
| `QUEUEMIND_X_CONSUMER_SECRET` | X Consumer Secret for CRC challenge and `X-Twitter-Webhooks-Signature` | Required for live X | None | X Consumer Secret | **Yes** |
| `QUEUEMIND_X_ACCOUNT_TENANT_MAP` | JSON map of `{for_user_id: tenant_slug}` | Required for live X | `{}` | `{"2244994945":"default"}` | No |
| `QUEUEMIND_INTAKE_MAX_ATTACHMENTS` | Max attachments per inbound message | Optional | `5` | `5` (`0`–`50`) | No |
| `QUEUEMIND_INTAKE_MAX_ATTACHMENT_BYTES` | Max declared metadata `size_bytes` per attachment | Optional | `10485760` | `10485760` (`10 MiB`) | No |
| `QUEUEMIND_INTAKE_ALLOWED_ATTACHMENT_MIMES` | Allowed MIME allowlist checked alongside safe extensions | Optional | `["application/pdf","image/png","image/jpeg","text/plain"]` | JSON list | No |

## 2. Eve Agent Runtime (`agent/`)

| Variable | Purpose | Required | Default | Example / Notes | Sensitive |
| --- | --- | --- | --- | --- | --- |
| `PORT` | HTTP listen port for `eve start` | Optional | `3000` (`4274` in Compose/Docker) | `4274` | No |
| `NODE_ENV` | Node runtime mode (`production` disables local dev auth) | Optional | Unset | `production` | No |
| `QUEUEMIND_ENV` | Runtime mode (`production` disables `localDev()`) | Optional | `development` | `production` | No |
| `QUEUEMIND_AUTH_SECRET` | HS256 JWT verification secret matching FastAPI (>= 32 chars) | **Required in production** | None | Must match backend secret | **Yes** |
| `QUEUEMIND_API_URL` | FastAPI base URL for Eve tools | Optional | `http://127.0.0.1:8000` | `http://backend:8000` | No |
| `QUEUEMIND_BACKEND_TIMEOUT_MS` | Backend tool HTTP timeout in ms | Optional | `10000` | `10000` | No |
| `QUEUEMIND_LLM_PROVIDER` | Model provider (`openrouter` or `gateway`) | Optional | `gateway` (`openrouter` in Compose/example) | `openrouter` | No |
| `QUEUEMIND_AGENT_MODEL` | Explicit model ID (required for `openrouter`) | Required for OpenRouter | `openai/gpt-6-luna-fast` (Gateway only) | `meta/muse-ember-1.1:free` | No |
| `QUEUEMIND_MODEL_CONTEXT_WINDOW` | Positive integer token window for OpenRouter model | Required for OpenRouter | None | `1048576` | No |
| `QUEUEMIND_MODEL_CONTEXT_WINDOWS` | Optional JSON map of `{modelId: tokens}` overrides | Optional | None | `{"openai/gpt-4o-mini":128000}` | No |
| `OPENROUTER_API_KEY` | OpenRouter API key | Required for live OpenRouter | None | `sk-or-v1-...` | **Yes** |
| `QUEUEMIND_USE_MOCK_MODEL` | Set `1` for offline deterministic `mockModel` | Optional | `0` | `1` | No |
| `QUEUEMIND_ALLOW_LOCAL_DEV_AUTH` / `EVE_DEV` | Allow Eve `localDev()` outside production when set to `1` | Optional | Unset | `1` (dev only; blocked in prod) | No |
| `QUEUEMIND_BACKEND_TOKEN` / `_USERNAME` / `_PASSWORD` | Optional non-HTTP dev CLI fallback credentials (never used for BFF operator sessions) | Optional | None | Dev `eve dev` TUI only | **Yes** |
| `QUEUEMIND_PYTHON` | Explicit Python executable for `agent/tests/` and `agent/evals/` | Optional | Auto-detect `.venv` or `PATH` | `/path/to/.venv/bin/python` | No |
| `QUEUEMIND_EVAL_LIVE` | Set `1` to run live OpenRouter eval suites (`npm run eval:live`) | Optional | Unset | `1` | No |
| `QUEUEMIND_EVAL_API_URL` / `_BACKEND_TOKEN` / `_USE_MOCK_MODEL` | Internal harness variables set by `evals.config.ts` | Internal | Managed | Do not set manually | Yes (token) |
| `EVE_TELEMETRY_DISABLED` | Disable Eve CLI telemetry (`1`) | Optional | Unset (`1` in Dockerfile/CI) | `1` | No |

## 3. Next.js Operator Dashboard & BFF (`web/`)

| Variable | Purpose | Required | Default | Example / Notes | Sensitive |
| --- | --- | --- | --- | --- | --- |
| `NODE_ENV` | Next.js mode (`production` sets `Secure` cookie default) | Optional | `development` (`production` in Docker) | `production` | No |
| `PORT` / `HOSTNAME` | Standalone Next.js listen port and host (`web/Dockerfile`) | Optional | `3000` / `0.0.0.0` | `3000` | No |
| `QUEUEMIND_API_URL` | Server-side FastAPI upstream URL | Optional | `http://127.0.0.1:8000` | `http://backend:8000` | No |
| `QUEUEMIND_EVE_URL` | Server-side Eve channel upstream URL | Optional | `http://127.0.0.1:4274` | `http://agent:4274` | No |
| `QUEUEMIND_WEB_ORIGIN` | Allowed `Origin`/`Referer` for CSRF validation | Optional | `http://localhost:3000` | `http://localhost:3000` | No |
| `QUEUEMIND_COOKIE_SECURE` | Override cookie `Secure` flag (`true` or `false`) | Optional | `true` in prod, `false` in dev | `false` for local HTTP Compose | No |
| `QUEUEMIND_BACKEND_TIMEOUT_MS` | BFF proxy timeout for FastAPI (ms) | Optional | `10000` | `10000` | No |
| `QUEUEMIND_EVE_TIMEOUT_MS` | BFF proxy non-streaming timeout for Eve (ms) | Optional | `30000` | `30000` | No |
| `NEXT_TELEMETRY_DISABLED` | Disable Next.js telemetry (`1` in Docker/CI) | Optional | Unset | `1` | No |

## 4. Compose PostgreSQL (`docker-compose.yml`)

| Variable | Purpose | Required | Default | Example | Sensitive |
| --- | --- | --- | --- | --- | --- |
| `POSTGRES_DB` | Database name | Optional | `queuemind` | `queuemind` | No |
| `POSTGRES_USER` | Database user | Optional | `queuemind` | `queuemind` | No |
| `POSTGRES_PASSWORD` | Database password | **Required** | None (errors if unset) | Strong random password | **Yes** |
| `POSTGRES_HOST_PORT` | Host port mapped to container `5432` on `127.0.0.1` | Optional | `5432` | `5433` (avoids host PG conflict) | No |
