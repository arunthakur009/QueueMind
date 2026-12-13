# Local Development Guide

This guide covers running all three QueueMind services locally without containers.

## 1. Python Environment & Backend (`queuemind/`)

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Configure environment:

```bash
cp .env.example .env
```

Initialize or migrate the local SQLite database (`queuemind.db` by default) and optionally seed the 7 fixture cases (8 messages):

```bash
python -m scripts.init_db
python -m scripts.seed
```

> `scripts.seed` populates **no default operator accounts**. Provision at least one operator account before logging in:

```bash
QUEUEMIND_INIT_PASS='ChangeMeStrongPass123!' python -m scripts.create_user \
  --username ops-admin \
  --display-name "Operations Admin" \
  --role admin \
  --password-env QUEUEMIND_INIT_PASS
```

Or for local evaluation of multi-role workflows, explicitly opt in to the five public non-production demo accounts (`demo-admin`, `demo-ops`, `demo-manager`, `demo-agent`, `demo-agent-2`, password `QueueMindDemo2026!`):

```bash
QUEUEMIND_ENABLE_DEMO_USERS=true python -m scripts.seed_demo_users
```

*(Disabled by default, rejected when `QUEUEMIND_ENV=production`, and strictly local/isolated unless run against your shared deployment database.)*

Start FastAPI on port `8000` (Terminal 1):

```bash
uvicorn queuemind.api.main:app --host 127.0.0.1 --port 8000 --reload
```

## 2. Vercel Eve Agent (`agent/`)

Node.js `24.x` (`v24.24.0` used in CI and containers; Node `26.x` is declared in `agent/package.json`) is required.

```bash
cd agent
npm ci
cp .env.example .env.local
```

Choose one inference mode in `agent/.env.local`:

- **Offline / Mock Mode:** Set `QUEUEMIND_USE_MOCK_MODEL=1` and `QUEUEMIND_ALLOW_LOCAL_DEV_AUTH=1` (only outside production) if testing without OpenRouter.
- **Live OpenRouter Mode:** Set `QUEUEMIND_LLM_PROVIDER=openrouter`, `QUEUEMIND_AGENT_MODEL=<model-id>` (e.g., `meta/muse-ember-1.1:free`), `QUEUEMIND_MODEL_CONTEXT_WINDOW=<int>`, `OPENROUTER_API_KEY=<key>`, and `QUEUEMIND_AUTH_SECRET=<matching-fastapi-secret>`.

Build and start Eve on port `4274` (Terminal 2):

```bash
cd agent
npx eve build --skip-sandbox-prewarm
PORT=4274 npm run start
```

Or for interactive terminal development (`eve dev`):

```bash
cd agent
npm run dev
```

## 3. Next.js Operator Dashboard (`web/`)

```bash
cd web
npm ci
cp .env.example .env.local
```

Verify `web/.env.local` points to the local backend and Eve ports (`QUEUEMIND_API_URL=http://127.0.0.1:8000`, `QUEUEMIND_EVE_URL=http://127.0.0.1:4274`, `QUEUEMIND_WEB_ORIGIN=http://localhost:3000`).

Start Next.js on port `3000` (Terminal 3):

```bash
cd web
npm run dev
```

Open `http://localhost:3000` and sign in with the user created via `scripts.create_user`.

> **Important:** When running Next.js alongside Eve HTTP channel authentication (`buildEveChannelAuth()`), ensure both FastAPI and Eve share the exact same `QUEUEMIND_AUTH_SECRET` value (or leave `QUEUEMIND_ENV=development` with matching explicit `QUEUEMIND_AUTH_SECRET` in both processes so JWT signatures match).
