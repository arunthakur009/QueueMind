# Troubleshooting Guide

### 1. `/health` returns `200`, but `/ready` fails with `503`
- **Cause:** Database schema is missing migrations (`REQUIRED_SCHEMA_TABLES` check failed) or `QUEUEMIND_AUTH_SECRET` is missing/<32 chars in `QUEUEMIND_ENV=production`.
- **Fix:** Run `.venv/bin/python -m alembic upgrade head` (or inspect `migrate` container logs) and verify `QUEUEMIND_AUTH_SECRET` is configured.

### 2. `POST /auth/token` returns `503`
- **Cause:** Unmigrated database missing `users` / `tenants` tables, unreachable PostgreSQL, or missing production signing secret (`QUEUEMIND_AUTH_SECRET`).
- **Fix:** Check `GET /ready` JSON detail, run `alembic upgrade head`, verify `DATABASE_URL` connectivity, and confirm `QUEUEMIND_AUTH_SECRET` length >= 32 in production.

### 3. PostgreSQL connection errors
- **Cause:** Wrong credentials, PostgreSQL not yet finished initializing, or non-`psycopg` DSN prefix.
- **Fix:** Confirm `DATABASE_URL` / `QUEUEMIND_DATABASE_URL` credentials match `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB`; check `podman logs queuemind_postgres_1`.

### 4. Missing migrations / legacy audit rows failing verification
- **Cause:** Database upgraded partially or pre-multi-tenant `audit_logs` lacked hash-chain columns.
- **Fix:** Run `.venv/bin/python -m alembic upgrade head` (which includes `c7d8e9f0a1b2_backfill_legacy_audit_hash_chain`), then `.venv/bin/python -m scripts.verify_audit`.

### 5. Missing Python executable in Eve tests or evals (`ENOENT`)
- **Cause:** `.venv` is absent or `npm test` ran outside a Python environment.
- **Fix:** Create `.venv` and install backend dependencies (`python -m venv .venv && .venv/bin/pip install -e .`), or set `QUEUEMIND_PYTHON=/path/to/python`.

### 6. Eve agent not starting, healthcheck failing, or `/api/eve/v1/session` returning `401`/`503`
- **Cause:** Missing `agent/.output` build, wrong `PORT`, stale `eve start` process, or `QUEUEMIND_AUTH_SECRET` missing/mismatched between FastAPI and Eve. In production (`NODE_ENV=production` or `QUEUEMIND_ENV=production`), Eve requires explicit `QUEUEMIND_AUTH_SECRET`; in non-production monorepo dev, Eve falls back to reading `QUEUEMIND_AUTH_SECRET` from root `.env` only when running locally in `agent/`. When Eve returns `503 auth_not_configured`, `QUEUEMIND_AUTH_SECRET` is missing in the Eve runtime.
- **Fix:** Ensure `QUEUEMIND_AUTH_SECRET` (>= 32 chars in production) matches FastAPI (`agent/.env.local` or root `.env` in local dev, or root `.env` / Compose `environment:` in containers), run `cd agent && npx eve build --skip-sandbox-prewarm`, and restart `PORT=4274 npm run start`.

### 7. OpenRouter configuration failures
- **Cause:** `QUEUEMIND_LLM_PROVIDER=openrouter` requires explicit `OPENROUTER_API_KEY`, `QUEUEMIND_AGENT_MODEL`, and `QUEUEMIND_MODEL_CONTEXT_WINDOW` (non-placeholder, positive integer).
- **Fix:** Supply real values in `agent/.env.local` (or root `.env` for Compose), or set `QUEUEMIND_USE_MOCK_MODEL=1` for offline mock mode.

### 8. Next.js BFF connection errors (`503` / `504` / `403`)
- **Cause:** `QUEUEMIND_API_URL` / `QUEUEMIND_EVE_URL` unreachable, or `Origin` / `X-CSRF-Token` mismatch against `QUEUEMIND_WEB_ORIGIN`.
- **Fix:** Ensure FastAPI (`8000`) and Eve (`4274`) are running; verify `QUEUEMIND_WEB_ORIGIN` matches the browser URL (e.g. `http://localhost:3000`); note `qm_session` / `qm_csrf` default to `Secure` in production unless `QUEUEMIND_COOKIE_SECURE=false` is set for local HTTP testing.

### 9. Podman short-name image resolution error (`postgres:16-alpine` or `queuemind_agent`)
- **Cause:** Podman `short-name-mode` rejects unqualified image names when an image has not been explicitly qualified or locally tagged.
- **Fix:** Use the current [docker-compose.yml](../../docker-compose.yml) and Dockerfiles, which qualify `docker.io/library/...` and `localhost/queuemind-*:latest`.

### 10. Podman `agent` build fails with `EXDEV: cross-device link not permitted`
- **Cause:** Host `agent/.output` copied into an overlayfs lower layer forces Eve's `.output.eve-backup-*` rename across overlay layers.
- **Fix:** Ensure [agent/.dockerignore](../../agent/.dockerignore) is present and [agent/Dockerfile](../../agent/Dockerfile) clears `.output .output.eve-backup-* .eve` in the build `RUN` layer before `npx eve build --skip-sandbox-prewarm`.

### 11. Port conflicts (`5432`, `8000`, `4274`, `3000`)
- **Cause:** Host PostgreSQL or another local dev server is bound to the same port.
- **Fix:** Pass `POSTGRES_HOST_PORT=5433 podman-compose up -d` when host PostgreSQL already uses `5432`, or stop conflicting dev servers before starting containers.

### 12. Failed audit verification (`AUDIT CHAIN FAILURE` or `/audit/verify` `valid: false`)
- **Cause:** Out-of-band SQL modification/deletion in `audit_logs` or unsealed legacy records.
- **Fix:** Inspect the reported `sequence_number` errors from `python -m scripts.verify_audit`; if upgrading from an older schema, ensure `c7d8e9f0a1b2` ran. Otherwise treat as potential audit tampering and restore from a verified `pg_dump` backup.
