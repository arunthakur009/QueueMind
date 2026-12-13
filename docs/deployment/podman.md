# Podman Deployment Guide

QueueMind AI's multi-container Compose stack has been verified with **Podman `4.9.3`** (`netavark`, `overlay`) and **`podman-compose` `1.0.6`**.

> **Scope Note:** The local Podman run validated a **real production-mode container stack with seeded PostgreSQL and authenticated traffic**, not a **production infrastructure deployment** (no external KMS/secrets manager, TLS termination, multi-node HA, Redis rate limiting, or live external integrations).

## 1. Prerequisites & Configuration

```bash
podman --version        # verified on 4.9.3
podman-compose --version # verified on 1.0.6
```

Create `.env` at the repository root with strong credentials (never commit `.env`):

```env
POSTGRES_DB=queuemind
POSTGRES_USER=queuemind
POSTGRES_PASSWORD=<strong-db-password>
QUEUEMIND_AUTH_SECRET=<32+-char-random-secret>
```

For live OpenRouter inference inside the `agent` container, also set `QUEUEMIND_LLM_PROVIDER=openrouter`, `QUEUEMIND_AGENT_MODEL`, `QUEUEMIND_MODEL_CONTEXT_WINDOW`, and `OPENROUTER_API_KEY` (or set `QUEUEMIND_USE_MOCK_MODEL=1` for mock inference).

If PostgreSQL is already listening on host port `5432`, override `POSTGRES_HOST_PORT` (e.g. `POSTGRES_HOST_PORT=5433`) when starting Compose.

## 2. Podman Compatibility Decisions in `docker-compose.yml` & Dockerfiles

1. **Fully qualified image names:** `postgres` uses `docker.io/library/postgres:16-alpine`; base images use `docker.io/library/python:3.12-slim` and `docker.io/library/node:24-slim`; locally built services define explicit `localhost/` tags (`localhost/queuemind-migrate:latest`, `localhost/queuemind-backend:latest`, `localhost/queuemind-agent:latest`, `localhost/queuemind-web:latest`) so Podman never attempts short-name registry lookups.
2. **Eve OverlayFS `.output` isolation ([agent/Dockerfile](../../agent/Dockerfile) + [agent/.dockerignore](../../agent/.dockerignore)):** `agent/.dockerignore` prevents host `.output`, `.eve`, `node_modules`, and `.env*` files from entering `COPY . .`, and `rm -rf .output .output.eve-backup-* .eve` runs in the same layer before `npx eve build --skip-sandbox-prewarm` to avoid `EXDEV: cross-device link not permitted` when renaming a lower-layer directory.
3. **`CMD-SHELL` healthchecks:** `backend`, `agent`, and `web` use `CMD-SHELL` strings because `podman-compose` 1.0.6 misquotes `CMD` list healthchecks. (`podman build` defaults to OCI format and emits a harmless warning ignoring Dockerfile `HEALTHCHECK`, while Compose `CMD-SHELL` healthchecks run cleanly.)
4. **One-shot `migrate` ordering without `--requires` conflict:** `podman-compose` 1.0.6 ignores `depends_on` conditions, and Podman 4.9.3 errors on `--requires` if a running service requires an exited one-shot container (`migrate`) that itself depends on running `postgres`. Accordingly, `migrate` polls PostgreSQL until reachable before running `alembic upgrade head`, and `backend` waits until `SELECT version_num FROM alembic_version` contains every repository head revision (`ScriptDirectory.get_heads()`) before starting `uvicorn`.

## 3. Build, Start & Verify

```bash
podman-compose config
podman pull docker.io/library/postgres:16-alpine
podman-compose build
POSTGRES_HOST_PORT=5433 podman-compose up -d
```

Check container states, healthchecks, and logs:

```bash
podman-compose ps
podman-compose logs --tail=200
curl -fsS http://127.0.0.1:8000/ready
curl -fsS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3000/login
podman exec queuemind_agent_1 node -e "fetch('http://127.0.0.1:4274/eve/v1/health').then(async r=>console.log(r.status, await r.text()))"
```

## 4. Seed & Provision Operators (Demo / Verification Environments)

```bash
podman exec queuemind_backend_1 python -m scripts.seed
podman exec -it queuemind_backend_1 python -m scripts.create_user \
  --username ops-admin \
  --display-name "Operations Admin" \
  --role admin
```

For dedicated hackathon/demo evaluations (`QUEUEMIND_ENV=demo` set in `.env`), idempotently provision the five shared public demo accounts (`demo-admin`, `demo-ops`, `demo-manager`, `demo-agent`, `demo-agent-2`, password `QueueMindDemo2026!`) into PostgreSQL:

```bash
podman exec -e QUEUEMIND_ENABLE_DEMO_USERS=true queuemind_backend_1 python -m scripts.seed_demo_users
```

> **Guardrail:** `scripts.seed_demo_users` refuses execution when `QUEUEMIND_ENV=production` or when `QUEUEMIND_ENABLE_DEMO_USERS` is unset/`false`. Public hackathon demo credentials are strictly for isolated synthetic-data demo deployments.

## 5. Restart, Stop & Destructive Cleanup

```bash
# Non-destructive stop (preserves postgres_data volume)
podman-compose down

# Restart existing built containers
POSTGRES_HOST_PORT=5433 podman-compose up -d --no-build
```

> **Warning:** `podman-compose down -v` **permanently deletes** the `queuemind_postgres_data` volume and all persisted cases, users, approvals, and audit logs. Use only for disposable test environments.
