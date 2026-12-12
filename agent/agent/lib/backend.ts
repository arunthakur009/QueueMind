import { z } from "zod";

const DEFAULT_API_URL = "http://127.0.0.1:8000";
const REQUEST_TIMEOUT_MS = 10_000;

export function getBackendBaseUrl(): string {
  const baseUrl =
    process.env.QUEUEMIND_EVAL_API_URL ?? process.env.QUEUEMIND_API_URL ?? DEFAULT_API_URL;
  return baseUrl.replace(/\/+$/, "");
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

export async function callBackend<T>(
  path: string,
  schema: z.ZodType<T>,
  options: {
    method?: "GET" | "POST";
    query?: Record<string, string | undefined>;
    body?: unknown;
  } = {},
): Promise<T> {
  const url = new URL(`${getBackendBaseUrl()}${path}`);
  if (options.query) {
    for (const [k, v] of Object.entries(options.query)) {
      if (v !== undefined && v !== "") {
        url.searchParams.set(k, v);
      }
    }
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method ?? "GET",
      headers: options.body ? { "Content-Type": "application/json" } : undefined,
      body: options.body ? JSON.stringify(options.body) : undefined,
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    throw new Error(`Failed to reach QueueMind backend at ${url.origin}: ${message}`);
  }

  const text = await response.text();
  if (!response.ok) {
    throw new Error(`QueueMind backend error (${response.status} ${path}): ${text}`);
  }

  let json: unknown;
  try {
    json = JSON.parse(text);
  } catch {
    throw new Error(`QueueMind backend returned non-JSON response for ${path}`);
  }

  return schema.parse(json);
}
