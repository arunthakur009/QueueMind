# Security Policy & Architecture Summary

## Implemented Security Controls

QueueMind AI enforces authentication, authorization, and data isolation server-side:

- **Password Storage:** Salted PBKDF2-HMAC-SHA256 at `600,000` iterations (`queuemind/security/passwords.py`).
- **Token Hygiene:** HS256 JWTs (`iss="queuemind-api"`, `aud="queuemind"`) are stored only in `HttpOnly` BFF cookies (`qm_session`) and an in-memory server-side Eve token vault (`verifiedTokenVault`), never in `localStorage`, `sessionStorage`, or LLM prompts.
- **CSRF & Allowlisted Proxies:** Mutating Next.js BFF endpoints validate `Origin`/`Referer` and `X-CSRF-Token`; `/api/backend/*` and `/api/eve/*` restrict upstream paths and reject traversal sequences.
- **RBAC & Anti-Self-Approval:** FastAPI enforces `support_agent`, `support_manager`, `ops_lead`, and `admin` from database records and blocks self-approval (`403 Forbidden`).
- **Multi-Tenant Isolation:** Queries filter by `principal.tenant_id`, returning `404 Not Found` and recording `CROSS_TENANT_ACCESS_BLOCKED` on cross-tenant IDs.
- **Secret Redaction & Fail-Closed Startup:** Logs and `audit_logs.details` redact API keys, `Bearer` tokens, passwords, and DSNs; production mode fails closed if `QUEUEMIND_AUTH_SECRET` (< 32 chars) or required schema tables are missing.

See [Security & Multi-Tenancy](docs/architecture/security.md) and [Known Limitations](docs/reference/limitations.md) for deployment hardening requirements (such as revoking SQL `UPDATE`/`DELETE` on `audit_logs` and enabling external Redis rate limiting).

## Handling Credentials & Reporting Issues

- Never commit `.env`, `.env.local`, OpenRouter keys, or signing secrets.
- Report suspected vulnerabilities privately to the repository maintainers rather than opening public issues with exploit payloads or credentials.
