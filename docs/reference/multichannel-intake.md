# Multi-Channel Inbound Complaint Intake

QueueMind supports multi-channel complaint intake through provider-specific adapters that authenticate requests, validate attachment metadata, resolve tenants server-side, attach a server-issued `TrustedIdentityContext`, normalize into `NormalizedInboundMessage`, and pass every message through the single existing deterministic pipeline: `ingest_complaint_message()`.

```text
Provider / Web Chat
  -> Signature / CRC / Challenge / Token Verification (queuemind/intake/security.py)
  -> Adapter Normalization & Tenant Mapping (queuemind/intake/{webchat,email,instagram,x_adapter}.py)
  -> Attachment Metadata Validation (queuemind/intake/attachments.py)
  -> Durable Inbox Ledger + Atomic Ingestion (queuemind/intake/service.py -> ingest_complaint_message)
```

---

## 1. Channel Operational Status

| Channel | Provider / Contract | Endpoints | Operational Status | Notes |
| --- | --- | --- | --- | --- |
| Web Chat (`website_chat`) | First-party signed session (`X-WebChat-Token`) or operator/user Bearer JWT | `POST /intake/webchat/session`, `POST /intake/webchat/messages` | **Operational locally & ready for deployment** | Requires `QUEUEMIND_WEBCHAT_SIGNING_SECRET` (>=32 chars) in `production`/`demo` for anonymous sessions. |
| Email (`email`) | Provider-neutral signed inbound email JSON webhook (`X-QueueMind-Signature`) | `POST /intake/webhooks/email` | **Locally testable & relay-ready** (no built-in SMTP/SES/SendGrid credentials in repo) | Fails closed (`503`) until `QUEUEMIND_EMAIL_WEBHOOK_SECRET` and `QUEUEMIND_EMAIL_TENANT_RECIPIENT_MAP` are configured. |
| Instagram (`instagram`) | Meta Instagram Graph API webhook (`X-Hub-Signature-256`, GET `hub.challenge`) | `GET /intake/webhooks/instagram`, `POST /intake/webhooks/instagram` | **Adapter & cryptographic verification implemented; live Meta integration unconfigured** | Fails closed (`503`) until `QUEUEMIND_INSTAGRAM_APP_SECRET`, `QUEUEMIND_INSTAGRAM_VERIFY_TOKEN`, and `QUEUEMIND_INSTAGRAM_ACCOUNT_TENANT_MAP` are configured. |
| X (`x`) | X Account Activity API webhook (`X-Twitter-Webhooks-Signature`, GET `crc_token`) | `GET /intake/webhooks/x`, `POST /intake/webhooks/x` | **Adapter & CRC/HMAC verification implemented; live X integration unconfigured** | Fails closed (`503`) until `QUEUEMIND_X_CONSUMER_SECRET` and `QUEUEMIND_X_ACCOUNT_TENANT_MAP` are configured. |

Inspect runtime configuration status (without exposing secrets) via `GET /intake/channels` (requires authenticated JWT).

---

## 2. Identity Verification Boundaries

- **Unforgeable Server-Side Context:** `TrustedIdentityContext` requires an internal `_TRUST_SEAL` sentinel and raises `PermissionError` if `identity_verified=True` is attempted for `instagram` or `x`.
- **Forbidden Untrusted Payload Fields:** Intake endpoints reject client-supplied `identity_verified`, `tenant_id`, `tenant_slug`, `customer_id`, `customer_email`, and `customer_phone` overrides.
- **Tenant Isolation:** Every webhook resolves tenant ownership solely from server-side maps (`email_tenant_recipient_map`, `instagram_account_tenant_map`, `x_account_tenant_map`, or signed session/JWT claims). Unknown or unmapped account IDs are rejected with HTTP `422`.
- **Anonymous Web Chat:** Anonymous visitors get an isolated `webchat:<conversation_id>` identity (`identity_verified=False`). Supplying `claimed_contact_email` or `claimed_contact_phone` stores only unverified metadata and never merges into an existing verified customer.
- **Email Auth Check:** Even with a valid `X-QueueMind-Signature`, `identity_verified=True` requires strict identity binding: `spf == "pass"`, `dkim == "pass"`, `dmarc == "pass"`, domain alignment between `From` domain and `dkim_domain` (plus `spf_domain` when provided), not forwarded/resent, and no display-name email impersonation. Forwarded, unaligned, or failed-auth emails stay isolated as `unverified-email:<event_id>`.
- **Social Channels:** Instagram and X messages remain `identity_verified=False` regardless of follower count or contact details written inside message text.

---

## 3. Attachment Security Policy

Validated in `queuemind/intake/attachments.py`:

- Configurable limits: `QUEUEMIND_INTAKE_MAX_ATTACHMENTS` (default `5`), `QUEUEMIND_INTAKE_MAX_ATTACHMENT_BYTES` (default `10485760`), and `QUEUEMIND_INTAKE_ALLOWED_ATTACHMENT_MIMES`.
- Safe extensions only: `.pdf`, `.png`, `.jpg`, `.jpeg`, `.txt`. Executable/script/markup/archive formats (`.exe`, `.sh`, `.html`, `.svg`, `.js`, `.php`, `.py`, `.zip`, `.rar`, `.7z`, etc.), double extensions (e.g., `.png.pdf`), and dotfiles are rejected.
- Path traversal (`..`, `/`, `\`, encoded slashes, Unicode confusable slashes, null bytes), private/local download URLs (SSRF guard), and inline binary blobs (`content`, `content_bytes`, `data_base64`) are rejected.
- Declared MIME types are cross-checked independently against file extensions; metadata is stored with `content_supplied=false` and `intake_validated=true` (attachment content is never passed into LLM context).

---

## 4. Retry Behavior, Concurrency & Durable Inbox

- Every accepted normalized message is recorded in `inbound_webhook_events` (`alembic` revision `d1e2f3a4b5c6`) keyed by unique `(tenant_id, channel, external_event_id)` alongside `complaint_messages` unique constraint `(tenant_id, channel, external_message_id)`.
- Replayed webhooks or duplicate `client_message_id` submissions return `200 OK` with `idempotent_replay: true`, preserving the original `case_reference` and `message_id` without inflating counts or scores.
- Concurrent webhook deliveries serialize cleanly using nested savepoints and PostgreSQL row locks (`FOR UPDATE` on `cases`/`approvals`).
- Transient ingestion failures mark the inbox row `FAILED` and return HTTP `500`/`503` (safe for provider retry) rather than silently acknowledging with `200`.

---

## 5. Safe Local Testing Examples

### Web Chat (Anonymous Session + Message)

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/intake/webchat/session | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")
curl -s -X POST http://127.0.0.1:8000/intake/webchat/messages \
  -H "Content-Type: application/json" \
  -H "X-WebChat-Token: $TOKEN" \
  -d '{"client_message_id":"demo-wc-1","sender_name":"Test Visitor","message_text":"Water heater is sparking and smells burnt!"}'
```

### Signed Inbound Email Webhook (Local Development)

Configure `.env`:
```env
QUEUEMIND_EMAIL_WEBHOOK_SECRET=local-dev-email-secret-placeholder-123456
QUEUEMIND_EMAIL_TENANT_RECIPIENT_MAP={"support@local.test":"default"}
```
Sign payload bytes with `HMAC-SHA256` into `X-QueueMind-Signature: sha256=<hex>` and POST to `/intake/webhooks/email`.

---

## 6. Manual Setup Steps for Real Providers

1. **Email Relay (SES / SendGrid / Postmark worker):** Deploy an edge/relay parser verifying raw SPF/DKIM/DMARC, stripping binary attachments to object storage, signing canonical JSON payloads with `QUEUEMIND_EMAIL_WEBHOOK_SECRET`, and configuring `QUEUEMIND_EMAIL_TENANT_RECIPIENT_MAP`.
2. **Meta Instagram Graph API:** Create a Meta App, enable Instagram Messaging webhooks, set `QUEUEMIND_INSTAGRAM_APP_SECRET`, `QUEUEMIND_INSTAGRAM_VERIFY_TOKEN`, and `QUEUEMIND_INSTAGRAM_ACCOUNT_TENANT_MAP={"<ig_account_id>":"<tenant_slug>"}`, and register `https://<host>/intake/webhooks/instagram`.
3. **X Account Activity API:** Register an Account Activity dev/prod environment, set `QUEUEMIND_X_CONSUMER_SECRET` and `QUEUEMIND_X_ACCOUNT_TENANT_MAP={"<user_id>":"<tenant_slug>"}`, and register `https://<host>/intake/webhooks/x` (responds to `GET ?crc_token=...`).
