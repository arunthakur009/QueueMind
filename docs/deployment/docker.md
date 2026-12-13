# Docker Deployment Guide

[docker-compose.yml](../../docker-compose.yml), [Dockerfile](../../Dockerfile), [agent/Dockerfile](../../agent/Dockerfile), and [web/Dockerfile](../../web/Dockerfile) are compatible with Docker Compose v2 as well as Podman Compose.

> **Verification Disclosure:** Container build and runtime validation on this repository's host was executed with **Podman `4.9.3` / `podman-compose` `1.0.6`**. **Docker Engine (`docker` / `docker compose`) deployment was not executed** because Docker Engine was not installed on the validation host; Podman validation is not a substitute for testing under a live Docker daemon.

## Standard Docker Compose Workflow

Ensure `.env` defines `POSTGRES_PASSWORD`, `QUEUEMIND_AUTH_SECRET` (>= 32 characters), and any live LLM credentials (`OPENROUTER_API_KEY`, `QUEUEMIND_AGENT_MODEL`, `QUEUEMIND_MODEL_CONTEXT_WINDOW`) or `QUEUEMIND_USE_MOCK_MODEL=1`.

```bash
docker compose config
docker compose build
docker compose up -d
docker compose ps
docker compose logs --tail=200
```

Verify endpoints once services become healthy:

```bash
curl -fsS http://127.0.0.1:8000/ready
curl -fsS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3000/login
```

## Provision Seeded Data & Public Demo Accounts (Hackathon / Staging Deployments Only)

Seed the synthetic complaint dataset cleanly once migrations complete:

```bash
docker compose exec backend python -m scripts.seed
```

To provision the five shared **public hackathon demo accounts** (`demo-admin`, `demo-ops`, `demo-manager`, `demo-agent`, `demo-agent-2`, password `QueueMindDemo2026!`) into the shared PostgreSQL deployment, run against a dedicated **non-production** (`QUEUEMIND_ENV=demo`) isolated synthetic-data deployment only:

```bash
# Against a Docker Compose stack deployed with QUEUEMIND_ENV=demo:
docker compose exec -e QUEUEMIND_ENABLE_DEMO_USERS=true backend python -m scripts.seed_demo_users

# Or directly from a workstation/CI runner targeting the shared PostgreSQL DSN:
QUEUEMIND_ENV=demo \
QUEUEMIND_ENABLE_DEMO_USERS=true \
DATABASE_URL="postgresql+psycopg://queuemind:<db-password>@<shared-postgres-host>:5432/queuemind" \
  python -m scripts.seed_demo_users
```

> **Security Note:** Provisioning is disabled by default and **explicitly rejected when `QUEUEMIND_ENV=production`**. These credentials are public hackathon demo accounts and must never be used in real production environments. For non-demo environments, provision unique operator credentials with `python -m scripts.create_user`.

## Stop & Volume Warning

```bash
# Stop containers while preserving postgres_data volume
docker compose down
```

> **Warning:** `docker compose down -v` **permanently deletes** the `postgres_data` database volume.

## Notes on Compose Behavior Under Docker vs Podman

- Under Docker Compose v2, `depends_on` `condition: service_healthy` on `postgres` and `backend` is natively honored.
- `backend` additionally verifies `alembic_version` reaches repository heads before launching `uvicorn`, so schema readiness holds identically across both runtimes.
- `agent` (`PORT=4274`) is kept internal to the Compose network (`http://agent:4274`) and is accessed from browsers only through the Next.js BFF (`/api/eve/*`).
