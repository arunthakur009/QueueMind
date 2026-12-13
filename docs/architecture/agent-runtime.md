# Eve Agent Runtime

The AI operations layer under `agent/` is built with **Vercel Eve `1.11.0`**, **AI SDK `7.1.4`**, and **`@openrouter/ai-sdk-provider` `3.1.0`**.

## Entry Points & Components

| File | Purpose |
| --- | --- |
| [agent/agent/agent.ts](../../agent/agent/agent.ts) | Root `defineAgent` configuration (`reasoning: "high"`, dynamic model, HITL approval policy on `request_action_approval`). |
| [agent/agent/instructions.md](../../agent/agent/instructions.md) | System boundaries: never duplicate Python scoring rules, distinguish allegations from verified facts, refuse prompt injections/approval bypasses without invoking `request_action_approval`. |
| [agent/agent/channels/eve.ts](../../agent/agent/channels/eve.ts) | Exposes the Eve HTTP channel (`/eve/v1/*`) secured by `buildEveChannelAuth()`. |
| [agent/agent/lib/model.ts](../../agent/agent/lib/model.ts) | `defineDynamic` model resolver supporting OpenRouter, Vercel AI Gateway, and deterministic `mockModel` for offline evaluations. |
| [agent/agent/lib/auth.ts](../../agent/agent/lib/auth.ts) | HS256 JWT verification (`iss="queuemind-api"`, `aud="queuemind"`) and server-side `verifiedTokenVault`. |
| [agent/agent/lib/backend.ts](../../agent/agent/lib/backend.ts) | Zod-validated HTTP client to FastAPI with per-request operator JWT forwarding, correlation IDs, explicit timeouts, and bounded retries (`GET`-only for transient `503`/`502`/`504` failures). |

## Specialist Subagents

1. **`safety_risk_specialist` ([agent/agent/subagents/safety_risk_specialist/agent.ts](../../agent/agent/subagents/safety_risk_specialist/agent.ts)):** Investigates electrical, fire, physical safety, legal, and suspected fraud signals, summarizes evidence, identifies missing information, and recommends escalation.
2. **`case_investigation_specialist` ([agent/agent/subagents/case_investigation_specialist/agent.ts](../../agent/agent/subagents/case_investigation_specialist/agent.ts)):** Reviews repeated complaints, retrieves chronological customer history, identifies potential duplicates, and summarizes order and refund discrepancies.
3. **`verification_specialist` ([agent/agent/subagents/verification_specialist/agent.ts](../../agent/agent/subagents/verification_specialist/agent.ts)):** Read-only specialist retrieving stored order, refund, installation, and service-history records to flag `verified`, `contradicted`, `unverified`, or `unavailable` claims without inventing evidence or executing external actions.
4. **`response_drafting_specialist` ([agent/agent/subagents/response_drafting_specialist/agent.ts](../../agent/agent/subagents/response_drafting_specialist/agent.ts)):** Drafts evidence-grounded customer replies and resolution proposals using verified case facts, verification findings, intent-drift boundaries, and P0 safety safeguards, persisting validated drafts via FastAPI (`save_response_draft`).

All four subagents inherit the caller's authenticated `SessionAuthContext` via Eve's local subagent dispatcher, preserving tenant and RBAC isolation inside delegated tool calls.

## Typed FastAPI Tools

Root tools (`agent/agent/tools/`) and specialist verification tools (`agent/agent/subagents/{verification_specialist,response_drafting_specialist}/tools/`):

| Tool | Backend Endpoint | Notes |
| --- | --- | --- |
| `get_priority_queue` | `GET /queue` | Retrieves priority-ordered queue items. |
| `list_cases` | `GET /cases` | Filters by `priority`, `status`, `category`, `assigned_team`. |
| `get_case_details` | `GET /cases/{case_id}` | Fetches case metadata, customer, identities, messages, assessments, and approvals. |
| `get_case_history` | `GET /cases/{case_id}/messages` | Fetches chronological cross-channel message history. |
| `get_queue_summary` | `GET /analytics/summary` | Retrieves queue totals and distributions. |
| `assess_case` | `POST /cases/{case_id}/assess` | Invokes FastAPI's deterministic intelligence engine. |
| `request_action_approval` | `POST /cases/{case_id}/approvals` | Protected by `approval: always()` (and root `approval: "user-approval"`). Persists a `PENDING` approval only after Eve HITL operator confirmation; never executes external actions. |
| `validate_response_draft` | `POST /cases/{case_id}/drafts/validate` | Runs deterministic policy, P0 safety, evidence-grounding, and intent-drift checks before persistence. |
| `save_response_draft` | `POST /cases/{case_id}/drafts` | Persists a structured evidence-grounded response draft (never auto-approves or delivers). |
| `list_response_drafts` | `GET /cases/{case_id}/drafts` | Lists saved draft versions, policy status, and delivery attempts. |
| `verify_order_record` | `GET /cases/{case_id}/verification/order` | Read-only order claim comparison (specialist-scoped). |
| `verify_refund_status` | `GET /cases/{case_id}/verification/refund` | Read-only refund status vs claim comparison (distinguishes processed vs bank settlement). |
| `verify_installation_history` | `GET /cases/{case_id}/verification/installation` | Read-only installation history check (specialist-scoped). |
| `verify_service_history` | `GET /cases/{case_id}/verification/service-history` | Read-only prior repair/service record check (specialist-scoped). |

## Model Provider Selection

Model resolution (`resolveModelSelectionFromEnv` in `agent/agent/lib/model.ts`) obeys strict precedence:

1. **Mock Mode (`QUEUEMIND_USE_MOCK_MODEL=1` or `QUEUEMIND_EVAL_USE_MOCK_MODEL=1`):** Returns Eve's offline `mockModel` without external network calls or API keys.
2. **OpenRouter (`QUEUEMIND_LLM_PROVIDER=openrouter`):** Uses `createOpenRouter({ apiKey })(modelId)` and requires explicit non-placeholder `OPENROUTER_API_KEY`, `QUEUEMIND_AGENT_MODEL`, and positive integer `QUEUEMIND_MODEL_CONTEXT_WINDOW` (or `QUEUEMIND_MODEL_CONTEXT_WINDOWS` map entry).
3. **Vercel AI Gateway (`QUEUEMIND_LLM_PROVIDER=gateway`, default when unset):** Uses `QUEUEMIND_AGENT_MODEL` or `DEFAULT_GATEWAY_MODEL` (`"openai/gpt-6-luna-fast"`).

## Build & Production Server Behavior

- `npx eve build --skip-sandbox-prewarm` compiles the production Nitro bundle into `agent/.output/`.
- `npm run start` (`eve start`) binds `0.0.0.0` on `$PORT` (default `3000`; set to `4274` in [agent/Dockerfile](../../agent/Dockerfile) and [docker-compose.yml](../../docker-compose.yml)).
