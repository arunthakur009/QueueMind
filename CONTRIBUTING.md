# Contributing to QueueMind AI

Thank you for contributing to QueueMind AI.

## Engineering Principles

1. **Preserve Service Boundaries:** Keep deterministic classification, risk scoring, priority overrides, RBAC, tenant isolation, and persistence in `queuemind/` (Python/FastAPI). Do not duplicate backend rules inside Eve instructions (`agent/`) or dashboard components (`web/`).
2. **Never Bypass Safety or Governance:** Maintain Eve `approval: always()` gates, backend anti-self-approval checks, and non-executing mock adapter boundaries unless explicit live integrations are being built and reviewed.
3. **Never Commit Secrets or Databases:** Never commit `.env`, `.env.local`, API keys, or local `.db` files.

## Required Verification Before Opening a PR

Run all three component checks matching [.github/workflows/ci.yml](.github/workflows/ci.yml):

```bash
# 1. Python backend & linter
.venv/bin/ruff check .
.venv/bin/pytest -q

# 2. Eve agent typecheck, tests, build & offline mock evals
cd agent
npm run typecheck
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_PYTHON=../.venv/bin/python npm test
npx eve build --skip-sandbox-prewarm
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --exclude-tag live
cd ..

# 3. Next.js dashboard typecheck, lint, tests & production build
cd web
npm run typecheck
npm run lint
npm test
npm run build
cd ..
```

If you modify database models, include an additive Alembic migration under `alembic/versions/` and verify `alembic upgrade head` against PostgreSQL 16.
