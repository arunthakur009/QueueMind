# Configuration Management

QueueMind uses environment variables with strict validation in production (`QUEUEMIND_ENV=production`).

## Environment File Locations & Precedence

| Location | Consumer | Purpose |
| --- | --- | --- |
| `.env` (repo root) | FastAPI (`pydantic-settings`), Compose interpolation (`podman-compose` / `docker compose`) | Database DSN, `QUEUEMIND_AUTH_SECRET`, CORS, PostgreSQL pool, Compose service vars |
| `agent/.env.local` | Local `eve dev` / `eve start` CLI | Local Eve model provider, `OPENROUTER_API_KEY`, matching `QUEUEMIND_AUTH_SECRET` |
| `web/.env.local` | Local `next dev` / `next start` | Server-side `QUEUEMIND_API_URL`, `QUEUEMIND_EVE_URL`, `QUEUEMIND_WEB_ORIGIN`, cookie/timeout flags |

Precedence rules:
1. OS environment variables (`export ...` or Compose `environment:`) always override `.env` / `.env.local` files.
2. In Compose deployments, variables come from the root `.env` (or shell) and are interpolated into each container's `environment:` block (`agent/.env.local` and `web/.env.local` are excluded from image builds by `.dockerignore`).

Templates are provided at [.env.example](../../.env.example), [agent/.env.example](../../agent/.env.example), and [web/.env.example](../../web/.env.example). Never commit `.env`, `.env.local`, or real secrets.

## Fail-Closed Production & Public Demo Guards

When `QUEUEMIND_ENV=production`:
- FastAPI `validate_production_settings()` (`queuemind/config.py`) rejects missing or `< 32`-character `QUEUEMIND_AUTH_SECRET`, rejects `QUEUEMIND_ENABLE_DEMO_USERS=true`, rejects SQLite URLs unless `QUEUEMIND_ALLOW_SQLITE_IN_PRODUCTION=true`, and rejects wildcard `"*"` CORS origins.
- `python -m scripts.seed_demo_users` explicitly refuses to run even if `QUEUEMIND_ENABLE_DEMO_USERS=true`.
- Eve [auth.ts](../../agent/agent/lib/auth.ts) disables `localDev()` completely and throws `OperatorAuthError` (`503`) if `QUEUEMIND_AUTH_SECRET` is missing or shorter than `32` characters.
- Next.js [session.ts](../../web/src/lib/session.ts) sets the `Secure` attribute on `qm_session` and `qm_csrf` automatically when `NODE_ENV=production` unless overridden via `QUEUEMIND_COOKIE_SECURE=false` for local HTTP-only container testing.

When `QUEUEMIND_ENV=demo` (dedicated isolated hackathon/demo deployment):
- FastAPI still requires an explicit `>= 32`-character `QUEUEMIND_AUTH_SECRET` and non-wildcard CORS origins.
- Public demo accounts remain disabled unless an operator explicitly executes `python -m scripts.seed_demo_users` with `QUEUEMIND_ENABLE_DEMO_USERS=true` against the demo database (never implicitly at FastAPI startup).

See [Environment Variables Reference](../reference/environment-variables.md) for the complete parameter catalog.
