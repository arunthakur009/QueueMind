# Testing Guide

QueueMind tests cover unit logic, deterministic intelligence benchmarks, RBAC and tenant isolation, PostgreSQL 16 persistence, Eve HITL workflows, dashboard components, and full multi-service end-to-end execution.

## 1. Python Backend & Intelligence Tests

Run all Python tests and linter checks:

```bash
.venv/bin/pytest -q
.venv/bin/ruff check .
```

### Targeted Suites

- **Intelligence engine & benchmarks:**
  ```bash
  .venv/bin/pytest tests/intelligence/ -v
  .venv/bin/python -m scripts.run_benchmark
  ```
- **Security, JWT claims & fail-closed auth (`503` regression):**
  ```bash
  .venv/bin/pytest tests/security/ -v
  ```
- **Governance & mock external adapters:**
  ```bash
  .venv/bin/pytest tests/governance/ tests/integrations/ -v
  ```
- **Audit hash-chain integrity:**
  ```bash
  .venv/bin/pytest tests/audit/ -v
  .venv/bin/python -m scripts.verify_audit
  ```
- **PostgreSQL 16 persistence & Alembic migrations:**
  Requires local PostgreSQL 16 binaries (`/usr/lib/postgresql/16/bin/initdb`, `pg_ctl`) or skips cleanly:
  ```bash
  .venv/bin/pytest tests/database/test_postgres_persistence.py -v
  ```
- **Full multi-service live stack E2E (`Next.js BFF -> Eve -> FastAPI -> PostgreSQL 16`):**
  Requires PostgreSQL 16 binaries, Node `24+`, built `agent/.output`, and built `web/.next`; uses `QUEUEMIND_USE_MOCK_MODEL=1` for deterministic HTTP/streaming assertions:
  ```bash
  .venv/bin/pytest tests/integration/test_live_stack_e2e.py -v
  ```

## 2. Eve Agent Tests & Evaluations (`agent/`)

Tests in `agent/tests/` resolve the Python runtime via `QUEUEMIND_PYTHON`, `<repoRoot>/.venv`, or `PATH` (`python3`/`python`) using [python_env.ts](../../agent/tests/python_env.ts).

```bash
cd agent
npm run typecheck
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_PYTHON=../.venv/bin/python npm test
```

Run offline deterministic mock evaluations (keeps mock evaluations strictly separate from live LLM tests):

```bash
cd agent
npx eve build --skip-sandbox-prewarm
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --exclude-tag live --verbose
```

Run live OpenRouter evaluations (requires valid `OPENROUTER_API_KEY`, `QUEUEMIND_AGENT_MODEL`, and `QUEUEMIND_MODEL_CONTEXT_WINDOW` in `agent/.env.local`):

```bash
cd agent
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=0 QUEUEMIND_EVAL_LIVE=1 npx eve eval live --max-concurrency 2 --verbose
```

## 3. Next.js Operator Dashboard (`web/`)

Run TypeScript check, ESLint, Vitest unit/component tests (using mocked BFF/Eve responses), and production Next.js build:

```bash
cd web
npm run typecheck
npm run lint
npm test
npm run build
```

All 40 Vitest tests (`8` files) run in Node `24.24.0` and Node `26.15.0`; [web/tests/setup.ts](../../web/tests/setup.ts) binds jsdom's `localStorage` and `sessionStorage` explicitly for Node 25/26 compatibility.

## 4. Continuous Integration (`.github/workflows/ci.yml`)

GitHub Actions executes three independent jobs on pushes/PRs to `main` and `feat/*`:

1. `python-backend`: Spins up `postgres:16-alpine`, runs `ruff check .`, tests clean Alembic `upgrade head -> downgrade base -> upgrade head -> scripts.seed -> scripts.verify_audit`, and runs `pytest -q --ignore=tests/integration/test_live_stack_e2e.py`.
2. `eve-agent`: Sets up Python `3.12` (`.venv` with `pip install -e .` and `QUEUEMIND_PYTHON`) and Node `24`, runs `npm run typecheck`, `npm test`, `npx eve build --skip-sandbox-prewarm`, and `npx eve eval --exclude-tag live`.
3. `nextjs-dashboard`: Runs `npm run typecheck`, `npm run lint`, `npm test`, and `npm run build` on Node `24`.
