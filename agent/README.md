# QueueMind Eve Agent (`agent/`)

The QueueMind Eve Agent is built on **Vercel Eve `1.11.0`**, **AI SDK `7.1.4`**, and **`@openrouter/ai-sdk-provider` `3.1.0`**. It provides conversational triage, cross-channel investigation, and human-in-the-loop (HITL) approval proposals while delegating all deterministic scoring, RBAC, and persistence to the FastAPI backend.

For system-wide architecture and setup, see the [Root README](../README.md) and [Eve Agent Runtime Architecture](../docs/architecture/agent-runtime.md).

## Architecture

- **Root Agent ([agent/agent.ts](agent/agent.ts), [agent/instructions.md](agent/instructions.md)):** Configures `defineAgent` with dynamic model resolution (`createConfigurableModel`), `reasoning: "high"`, and `approval: "user-approval"` for `request_action_approval`. Enforces prompt-injection refusal rules and forbids duplicating Python priority logic.
- **Specialist Subagents (`agent/subagents/`):**
  - `safety_risk_specialist`: Investigates electrical, fire, physical safety, legal, and suspected fraud signals.
  - `case_investigation_specialist`: Investigates multi-message histories, duplicate complaints, and refund/order discrepancies.
  - `verification_specialist`: Read-only verification specialist comparing customer claims against backend order, refund, installation, and service-history records.
  - `response_drafting_specialist`: Drafts evidence-grounded customer replies and resolution proposals calibrated to verified records, active intent, and channel safety rules.
- **Typed Tools (`agent/tools/` & `agent/subagents/*/tools/`):** `get_priority_queue`, `list_cases`, `get_case_details`, `get_case_history`, `get_queue_summary`, `assess_case`, `request_action_approval` (`approval: always()`), `save_response_draft`, `list_response_drafts`, `validate_response_draft`, plus read-only verification tools (`verify_order_record`, `verify_refund_status`, `verify_installation_history`, `verify_service_history`) inside `verification_specialist` and `response_drafting_specialist`.
- **HTTP Channel & Auth ([agent/channels/eve.ts](agent/channels/eve.ts), [agent/lib/auth.ts](agent/lib/auth.ts)):** Mounts `/eve/v1/*` with `buildEveChannelAuth()`. Verifies HS256 JWTs (`iss="queuemind-api"`, `aud="queuemind"`) via `QUEUEMIND_AUTH_SECRET`, isolates caller tokens in an in-memory `verifiedTokenVault`, and propagates caller credentials per session into tools and delegated subagents via [agent/lib/backend.ts](agent/lib/backend.ts).

## Model Configuration ([agent/lib/model.ts](agent/lib/model.ts))

1. **Mock Mode (`QUEUEMIND_USE_MOCK_MODEL=1`):** Uses Eve's offline `mockModel` without external API keys.
2. **OpenRouter (`QUEUEMIND_LLM_PROVIDER=openrouter`):** Requires `OPENROUTER_API_KEY`, explicit `QUEUEMIND_AGENT_MODEL`, and integer `QUEUEMIND_MODEL_CONTEXT_WINDOW` (or `QUEUEMIND_MODEL_CONTEXT_WINDOWS`).
3. **Vercel AI Gateway (`QUEUEMIND_LLM_PROVIDER=gateway`, default when unset):** Uses `QUEUEMIND_AGENT_MODEL` or `DEFAULT_GATEWAY_MODEL` (`openai/gpt-6-luna-fast`).

## Local Execution, Tests & Evaluations

```bash
npm ci
cp .env.example .env.local
```

Run checks (see [Testing Guide](../docs/development/testing.md) for Python runtime resolution via `QUEUEMIND_PYTHON` or `../.venv`):

```bash
npm run typecheck
EVE_TELEMETRY_DISABLED=1 npm test
npx eve build --skip-sandbox-prewarm
```

Start the production Eve channel server on port `4274`:

```bash
PORT=4274 npm run start
```

Or launch the interactive terminal session:

```bash
npm run dev
```

Run offline deterministic mock evaluations vs. live OpenRouter evaluations separately:

```bash
# Offline mock evaluations (no external LLM calls)
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=1 npx eve eval --exclude-tag live --verbose

# Live OpenRouter evaluations (requires OPENROUTER_API_KEY, QUEUEMIND_AGENT_MODEL, QUEUEMIND_MODEL_CONTEXT_WINDOW)
EVE_TELEMETRY_DISABLED=1 QUEUEMIND_USE_MOCK_MODEL=0 QUEUEMIND_EVAL_LIVE=1 npm run eval:live
```
