# Database & Migrations

QueueMind AI uses **PostgreSQL 16** (`psycopg` v3) in production and **SQLite** for local development/testing.

## Connection Pooling & Timeouts (`queuemind/db/session.py`)

When configured with a PostgreSQL URL (`postgresql://`, `postgres://`, or `postgresql+psycopg://` normalized by `normalize_database_url`):
- `pool_size = QUEUEMIND_DB_POOL_SIZE` (default `10`)
- `max_overflow = QUEUEMIND_DB_MAX_OVERFLOW` (default `20`)
- `pool_timeout = QUEUEMIND_DB_POOL_TIMEOUT` (default `30` s)
- `pool_recycle = QUEUEMIND_DB_POOL_RECYCLE` (default `1800` s)
- `pool_pre_ping = True`
- Statement timeout (`options = -c statement_timeout=<QUEUEMIND_DB_STATEMENT_TIMEOUT_MS>`, default `5000` ms)

## Migrations (`alembic/`)

Apply all migrations:

```bash
.venv/bin/python -m alembic upgrade head
# or equivalently:
.venv/bin/python -m scripts.init_db
```

Inspect current revision and repository heads:

```bash
.venv/bin/python -m alembic current
.venv/bin/python -m alembic heads
```

Migration revisions:
1. `d8c4f10ab7a3` (`initial_schema`)
2. `52256634f0c9` (`phase4_hardening` — tenants, users, executions, audit hash-chain columns, indexes)
3. `c7d8e9f0a1b2` (`backfill_legacy_audit_hash_chain` — non-destructively seals legacy pre-multi-tenant `audit_logs` rows)
4. `d1e2f3a4b5c6` (`stage2_multichannel_intake` — durable `inbound_webhook_events` ledger and indexes)
5. `e2f3a4b5c6d7` (`stage3_response_drafts` — `response_drafts` and `response_delivery_attempts` tables, unique version/idempotency constraints, indexes)

### Rollback Caution

Take a database snapshot before downgrading. Only downgrade `52256634f0c9` (`alembic downgrade d8c4f10ab7a3`) if multi-tenant/user/execution tables are no longer required, as dropping those columns removes tenant, user, and hash-chain metadata.

## Backup & Restore (PostgreSQL)

```bash
# Backup
pg_dump --format=custom --no-owner --no-acl "$DATABASE_URL" > "queuemind_backup_$(date -u +%Y%m%dT%H%M%SZ).dump"

# Restore & verify audit integrity
pg_restore --clean --if-exists --no-owner --no-acl --dbname="$DATABASE_URL" queuemind_backup_<timestamp>.dump
.venv/bin/python -m scripts.verify_audit
```
