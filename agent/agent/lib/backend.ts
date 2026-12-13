import crypto from "node:crypto";
import type { SessionContext } from "eve/context";
import { z } from "zod";

import { resolveOperatorTokenFromSession } from "./auth.ts";

const DEFAULT_API_URL = "http://127.0.0.1:8000";
const DEFAULT_TIMEOUT_MS = 10_000;
const MAX_SAFE_RETRIES = 2;
const RETRYABLE_STATUS_CODES = new Set([502, 503, 504]);

export class BackendUnavailableError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "BackendUnavailableError";
  }
}

export class BackendHttpError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "BackendHttpError";
    this.status = status;
  }
}

export class BackendResponseError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "BackendResponseError";
  }
}

interface CachedToken {
  accessToken: string;
  expiresAtMs: number;
}

let cachedServiceToken: CachedToken | null = null;

export function resetBackendAuthCache(): void {
  cachedServiceToken = null;
}

export function getBackendBaseUrl(): string {
  const baseUrl =
    process.env.QUEUEMIND_EVAL_API_URL ?? process.env.QUEUEMIND_API_URL ?? DEFAULT_API_URL;
  return baseUrl.replace(/\/+$/, "");
}

function getRequestTimeoutMs(): number {
  const raw = process.env.QUEUEMIND_BACKEND_TIMEOUT_MS;
  if (!raw) return DEFAULT_TIMEOUT_MS;
  const parsed = Number.parseInt(raw, 10);
  if (!Number.isFinite(parsed) || parsed < 100 || parsed > 60_000) {
    return DEFAULT_TIMEOUT_MS;
  }
  return parsed;
}

export const CaseSchema = z.object({
  id: z.string(),
  case_reference: z.string(),
  customer_id: z.string().nullable(),
  title: z.string(),
  description: z.string(),
  category: z.string(),
  status: z.string(),
  priority: z.string(),
  assigned_team: z.string().nullable(),
  assigned_agent: z.string().nullable(),
  product_name: z.string().nullable(),
  order_reference: z.string().nullable(),
  latest_customer_request: z.string().nullable(),
  first_received_at: z.string(),
  last_received_at: z.string(),
  resolved_at: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
});

export const ComplaintMessageSchema = z.object({
  id: z.string(),
  channel: z.string(),
  external_message_id: z.string().nullable(),
  customer_id: z.string().nullable(),
  sender_name: z.string(),
  sender_identifier: z.string().nullable(),
  raw_text: z.string(),
  language: z.string().nullable(),
  received_at: z.string(),
  metadata: z.record(z.string(), z.unknown()),
  attachments: z.array(z.record(z.string(), z.unknown())),
  created_at: z.string(),
});

export const CaseMessageDetailSchema = z.object({
  relationship_type: z.string(),
  linked_at: z.string(),
  message: ComplaintMessageSchema,
});

export const RiskAssessmentSchema = z.object({
  id: z.string(),
  case_id: z.string(),
  priority: z.string(),
  risk_score: z.number().nullable(),
  confidence: z.number().nullable(),
  risk_types: z.array(z.string()),
  evidence: z.array(z.record(z.string(), z.unknown())),
  missing_information: z.array(z.string()),
  explanation: z.string(),
  requires_human_review: z.boolean(),
  assessed_at: z.string(),
});

export const ApprovalSchema = z.object({
  id: z.string(),
  case_id: z.string(),
  action_type: z.string(),
  proposed_action: z.record(z.string(), z.unknown()),
  status: z.string(),
  requested_by: z.string(),
  reviewed_by: z.string().nullable(),
  reviewer_comment: z.string().nullable(),
  created_at: z.string(),
  reviewed_at: z.string().nullable(),
});

export const CustomerSchema = z.object({
  id: z.string(),
  display_name: z.string(),
  email: z.string().nullable(),
  phone: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  identities: z.array(
    z.object({
      id: z.string(),
      customer_id: z.string(),
      channel: z.string(),
      external_identifier: z.string(),
      verified: z.boolean(),
      created_at: z.string(),
    }),
  ),
});

export const CaseDetailResponseSchema = z.object({
  case: CaseSchema,
  customer: CustomerSchema.nullable(),
  messages: z.array(CaseMessageDetailSchema),
  assessments: z.array(RiskAssessmentSchema),
  approvals: z.array(ApprovalSchema),
});

export const AssessCaseResponseSchema = z.object({
  case: CaseSchema,
  assessment: RiskAssessmentSchema,
  category: z.string(),
  applied_override: z.string().nullable(),
  score_breakdown: z
    .object({
      risk_severity: z.number(),
      customer_impact: z.number(),
      time_sensitivity: z.number(),
      unresolved_history: z.number(),
      public_exposure: z.number(),
      weighted_score: z.number(),
    })
    .nullable(),
});

export const QueueItemResponseSchema = z.object({
  case: CaseSchema,
  customer_name: z.string().nullable(),
  message_count: z.number(),
  latest_assessment: RiskAssessmentSchema.nullable(),
});

export const QueueSummaryResponseSchema = z.object({
  total_cases: z.number(),
  total_messages: z.number(),
  by_priority: z.record(z.string(), z.number()),
  by_category: z.record(z.string(), z.number()),
  by_status: z.record(z.string(), z.number()),
  requires_human_review_count: z.number(),
  pending_approvals_count: z.number(),
});

export const VerificationFindingSchema = z.object({
  status: z.enum(["verified", "contradicted", "unverified", "unavailable"]),
  verification_type: z.enum(["order", "refund", "installation", "service_history"]),
  case_reference: z.string(),
  evidence_summary: z.string(),
  evidence_source: z.string(),
  evidence_timestamp: z.string().nullable(),
  is_mock_source: z.boolean(),
  source_mode: z.enum(["mock_adapter", "internal_case_database", "unavailable"]),
  customer_claim_summary: z.string().nullable(),
  company_record_summary: z.record(z.string(), z.unknown()).nullable(),
  limitations: z.array(z.string()),
  missing_information: z.array(z.string()),
});

export type VerificationFinding = z.infer<typeof VerificationFindingSchema>;

const AuthTokenResponseSchema = z.object({
  access_token: z.string(),
  expires_in: z.number(),
});

function computeJitterBackoffMs(attempt: number, baseBackoffMs = 150): number {
  const exp = baseBackoffMs * 2 ** attempt;
  const jitter = Math.floor(Math.random() * 80);
  return exp + jitter;
}

async function resolveBearerToken(
  fetchImpl: typeof fetch,
  timeoutMs: number,
  correlationId: string,
  session?: SessionContext["session"],
): Promise<string | undefined> {
  if (session !== undefined) {
    const operatorToken = resolveOperatorTokenFromSession(session);
    if (operatorToken) {
      return operatorToken;
    }
    // If local-dev auth explicitly opted in, allow configured eval/dev service token below.
  }

  const directToken =
    process.env.QUEUEMIND_EVAL_BACKEND_TOKEN ?? process.env.QUEUEMIND_BACKEND_TOKEN;
  if (directToken && directToken.trim()) {
    return directToken.trim();
  }

  const username = process.env.QUEUEMIND_BACKEND_USERNAME?.trim();
  const password = process.env.QUEUEMIND_BACKEND_PASSWORD;
  if (!username || !password) {
    return undefined;
  }

  if (cachedServiceToken && cachedServiceToken.expiresAtMs - 10_000 > Date.now()) {
    return cachedServiceToken.accessToken;
  }

  const tokenUrl = new URL(`${getBackendBaseUrl()}/auth/token`);
  let response: Response;
  try {
    response = await fetchImpl(tokenUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Correlation-ID": correlationId,
      },
      body: JSON.stringify({ username, password }),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    throw new BackendUnavailableError(
      `Unable to authenticate against QueueMind backend at ${tokenUrl.origin}: ${message}`,
    );
  }

  if (!response.ok) {
    throw new BackendHttpError(
      response.status,
      `QueueMind service authentication failed (${response.status}). Check backend credentials.`,
    );
  }

  const json = await response.json();
  const parsed = AuthTokenResponseSchema.parse(json);
  cachedServiceToken = {
    accessToken: parsed.access_token,
    expiresAtMs: Date.now() + parsed.expires_in * 1000,
  };
  return cachedServiceToken.accessToken;
}

export interface CallBackendOptions {
  method?: "GET" | "POST";
  query?: Record<string, string | undefined>;
  body?: unknown;
  idempotencyKey?: string;
  /**
   * Retries are enabled by default ONLY for safe GET requests. Non-idempotent
   * POST calls (such as approval creation) never retry unless explicitly opted in.
   */
  retryable?: boolean;
  maxRetries?: number;
  timeoutMs?: number;
  correlationId?: string;
  fetchImpl?: typeof fetch;
  sleepImpl?: (ms: number) => Promise<void>;
  session?: SessionContext["session"];
}

export async function callBackend<T>(
  path: string,
  schema: z.ZodType<T>,
  options: CallBackendOptions = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const retryable = options.retryable ?? method === "GET";
  const maxRetries = retryable ? Math.min(options.maxRetries ?? MAX_SAFE_RETRIES, 3) : 0;
  const timeoutMs = options.timeoutMs ?? getRequestTimeoutMs();
  const correlationId = options.correlationId ?? crypto.randomUUID();
  const fetchImpl = options.fetchImpl ?? fetch;
  const sleepImpl =
    options.sleepImpl ?? ((ms: number) => new Promise((resolve) => setTimeout(resolve, ms)));

  const url = new URL(`${getBackendBaseUrl()}${path}`);
  if (options.query) {
    for (const [k, v] of Object.entries(options.query)) {
      if (v !== undefined && v !== "") {
        url.searchParams.set(k, v);
      }
    }
  }

  let refreshedTokenOn401 = false;
  const usesOperatorJwt = options.session?.auth.current?.authenticator === "queuemind-jwt";

  for (let attempt = 0; attempt <= maxRetries; attempt += 1) {
    const token = await resolveBearerToken(
      fetchImpl,
      timeoutMs,
      correlationId,
      options.session,
    );
    const headers: Record<string, string> = {
      "X-Correlation-ID": correlationId,
    };
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    if (options.idempotencyKey) {
      headers["Idempotency-Key"] = options.idempotencyKey;
    }
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    let response: Response;
    try {
      response = await fetchImpl(url, {
        method,
        headers,
        body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
        signal: AbortSignal.timeout(timeoutMs),
      });
    } catch (err) {
      if (attempt < maxRetries) {
        await sleepImpl(computeJitterBackoffMs(attempt));
        continue;
      }
      const message = err instanceof Error ? err.message : String(err);
      throw new BackendUnavailableError(
        `Failed to reach QueueMind backend at ${url.origin} (${correlationId}): ${message}. Do not fabricate case details; report backend unavailability.`,
      );
    }

    if (
      !usesOperatorJwt &&
      response.status === 401 &&
      !refreshedTokenOn401 &&
      process.env.QUEUEMIND_BACKEND_USERNAME &&
      process.env.QUEUEMIND_BACKEND_PASSWORD
    ) {
      refreshedTokenOn401 = true;
      cachedServiceToken = null;
      continue;
    }

    const text = await response.text();
    if (!response.ok) {
      if (RETRYABLE_STATUS_CODES.has(response.status) && attempt < maxRetries) {
        await sleepImpl(computeJitterBackoffMs(attempt));
        continue;
      }
      throw new BackendHttpError(
        response.status,
        `QueueMind backend error (${response.status} ${path}, correlation_id=${correlationId}): ${text}`,
      );
    }

    let json: unknown;
    try {
      json = JSON.parse(text);
    } catch {
      throw new BackendResponseError(
        `QueueMind backend returned malformed non-JSON response for ${path} (correlation_id=${correlationId}).`,
      );
    }

    try {
      return schema.parse(json);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      throw new BackendResponseError(
        `QueueMind backend response failed schema validation for ${path}: ${msg}`,
      );
    }
  }

  throw new BackendUnavailableError(`Exhausted retries contacting QueueMind backend at ${path}.`);
}
