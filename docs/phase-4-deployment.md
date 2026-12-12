# QueueMind AI — Phase 4 Deployment & Operations Runbook

## 1. Container & Service Architecture

QueueMind AI deploys as four coordinated services in `docker-compose.yml`:

1. **`postgres` (`postgres:16-alpine`)**: Primary relational database with healthcheck (`pg_isready`) and persistent volume `postgres_data`.
2. **`migrate`**: One-shot job using the backend image (`Dockerfile`) to run `alembic upgrade head` once PostgreSQL is healthy.
3. **`backend` (`Dockerfile`)**: Python 3.12 non-root FastAPI + Uvicorn service on port `8000` with SQLAlchemy connection pooling (`pool_size`, `max_overflow`, `pool_pre_ping=True`, `statement_timeout`), `/ready` Docker healthcheck, structured JSON logging, and `/metrics`.
4. **`agent` (`agent/Dockerfile`)**: Node 24 non-root Vercel Eve 1.11.0 runtime executing authenticated, correlation-traced HTTP requests against `http://backend:8000`.

> **Validation Note:** Local host verification ran FastAPI, Alembic migrations, and integration tests directly against a real **PostgreSQL 16.15** binary cluster (`initdb` / `pg_ctl`) on Linux, because Docker Engine is not installed on the current host. `Dockerfile`, `agent/Dockerfile`, and `docker-compose.yml` were authored and structurally reviewed, **not yet built or executed inside a Docker daemon**.

## 2. Environment Configuration

Copy placeholders (never commit `.env` or `agent/.env.local`):

```bash
cp .env.example .env
cp agent/.env.example agent/.env.local
```

### Mandatory Production Variables

- `QUEUEMIND_ENV=production`
- `DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:5432/<db>` (SQLite is rejected at startup unless `QUEUEMIND_ALLOW_SQLITE_IN_PRODUCTION=true`)
- `QUEUEMIND_AUTH_SECRET` (>= 32 cryptographic random characters; application startup & `/ready` fail fast if missing)
- `QUEUEMIND_CORS_ORIGINS` (explicit JSON list of allowed origins)
- `OPENROUTER_API_KEY`, `QUEUEMIND_LLM_PROVIDER=openrouter`, `QUEUEMIND_AGENT_MODEL`, `QUEUEMIND_MODEL_CONTEXT_WINDOW` (for live Eve LLM mode)
- `QUEUEMIND_BACKEND_USERNAME` & `QUEUEMIND_BACKEND_PASSWORD` (or pre-minted short-lived `QUEUEMIND_BACKEND_TOKEN`) for the Eve service user

## 3. Database Setup, Migrations & User Provisioning

```bash
# 1. Apply migrations cleanly
.venv/bin/python -m alembic upgrade head

# 2. Optional: seed Problem 22 demonstration dataset (non-production / staging only)
.venv/bin/python -m scripts.seed

# 3. Provision operational accounts (reads password from env or interactive prompt)
QUEUEMIND_INIT_PASS='<strong-password>' .venv/bin/python -m scripts.create_user \
  --username ops-lead \
  --display-name "Operations Lead" \
  --role ops_lead \
  --password-env QUEUEMIND_INIT_PASS

# 4. Verify audit hash chain integrity
.venv/bin/python -m scripts.verify_audit
```

## 4. Deployment & Rollback Procedures

### Standard Docker Compose Rollout

```bash
docker compose build
docker compose up -d postgres
docker compose run --rm migrate
docker compose up -d backend agent
curl -fsS http://127.0.0.1:8000/ready
```

### Rollback Procedure

1. Drain/stop traffic to `agent` and `backend` (`docker compose stop agent backend`).
2. Take an immediate snapshot (`pg_dump`) before reverting if schema changes occurred.
3. Revert application image tags (`git checkout <previous-tag>` / re-tag image).
4. If schema downgrade is required and additive migration `52256634f0c9` must be reversed (only after verifying new columns are not needed):
   ```bash
   .venv/bin/python -m alembic downgrade d8c4f10ab7a3
   ```
5. Restart services and verify `/ready` and `python -m scripts.verify_audit`.

## 5. Backup & Restore Procedures

### PostgreSQL Backup

```bash
pg_dump --format=custom --no-owner --no-acl "$DATABASE_URL" > "queuemind_backup_$(date -u +%Y%m%dT%H%M%SZ).dump"
```

### PostgreSQL Restore & Verification

```bash
pg_restore --clean --if-exists --no-owner --no-acl --dbname="$DATABASE_URL" queuemind_backup_<timestamp>.dump
.venv/bin/python -m scripts.verify_audit
```

## 6. Observability Endpoints

- `GET /health` — Unauthenticated liveness probe (`503` if database query fails).
- `GET /ready` — Unauthenticated readiness probe verifying `validate_production_settings()` and database connectivity.
- `GET /metrics` — Authenticated tenant-scoped JSON telemetry reporting `requests_total`, `server_errors_total`, `error_rate`, `latency_ms` (`p50_ms`, `p95_ms`, `max_ms`), `queue_size`, `cases_by_priority`, `pending_approvals`, and `agent_execution_failures_total`.
- Structured single-line JSON logs include `timestamp`, `level`, `logger`, `message`, `correlation_id`, route, HTTP status, and duration with automatic secret redaction.
