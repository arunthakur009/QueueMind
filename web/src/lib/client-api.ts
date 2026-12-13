import type {
  ApprovalDecisionRequest,
  ApprovalRead,
  AssessCaseResponse,
  AuditLogDetailRead,
  AuditLogFilters,
  AuditLogListResponse,
  AuditVerificationResponse,
  CaseAssignRequest,
  CaseDetailResponse,
  CaseRead,
  CaseStatusUpdateRequest,
  ExternalActionExecutionRead,
  HealthResponse,
  QueueFilters,
  QueueItemResponse,
  QueueSummaryResponse,
  SafeLoginResponse,
  SafeMeResponse,
  UserCreateRequest,
  UserListFilters,
  UserRead,
} from "./types";

export const CSRF_COOKIE_NAME = "qm_csrf";
export const CSRF_HEADER_NAME = "X-CSRF-Token";

export class BackendApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly correlationId: string | null;

  constructor(status: number, detail: string, correlationId: string | null = null) {
    super(detail);
    this.name = "BackendApiError";
    this.status = status;
    this.detail = detail;
    this.correlationId = correlationId;
  }
}

export function readCsrfTokenFromDocument(): string | null {
  if (typeof document === "undefined") {
    return null;
  }
  const cookies = document.cookie ? document.cookie.split(";") : [];
  for (const part of cookies) {
    const idx = part.indexOf("=");
    if (idx <= 0) {
      continue;
    }
    const name = part.slice(0, idx).trim();
    if (name === CSRF_COOKIE_NAME) {
      try {
        return decodeURIComponent(part.slice(idx + 1).trim());
      } catch {
        return part.slice(idx + 1).trim();
      }
    }
  }
  return null;
}

export function buildClientMutationHeaders(extra?: HeadersInit): Headers {
  const headers = new Headers(extra);
  if (!headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const csrfToken = readCsrfTokenFromDocument();
  if (csrfToken) {
    headers.set(CSRF_HEADER_NAME, csrfToken);
  }
  return headers;
}

export function generateCorrelationId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `qm-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

async function requestBffJson<T>(
  path: string,
  options: {
    method?: "GET" | "POST";
    body?: unknown;
    signal?: AbortSignal;
    headers?: HeadersInit;
  } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers =
    method === "POST" ? buildClientMutationHeaders(options.headers) : new Headers(options.headers);
  if (!headers.has("X-Correlation-ID")) {
    headers.set("X-Correlation-ID", generateCorrelationId());
  }

  const response = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
    signal: options.signal,
    ...(options.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
  });

  const correlationId = response.headers.get("X-Correlation-ID");
  if (!response.ok) {
    const errPayload = (await response.json().catch(() => ({}))) as { detail?: unknown };
    const detail =
      typeof errPayload.detail === "string" && errPayload.detail.trim().length > 0
        ? errPayload.detail
        : `Request failed with status ${response.status}`;
    throw new BackendApiError(response.status, detail, correlationId);
  }

  return (await response.json()) as T;
}

export async function loginOperator(payload: {
  username: string;
  password: string;
  tenant_slug?: string;
}): Promise<SafeLoginResponse> {
  const response = await fetch("/api/auth/login", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Correlation-ID": generateCorrelationId(),
    },
    credentials: "same-origin",
    body: JSON.stringify(payload),
  });
  const body = (await response.json().catch(() => ({}))) as { detail?: string } & Partial<SafeLoginResponse>;
  if (!response.ok || !body.user) {
    throw new Error(body.detail ?? `Login failed (${response.status})`);
  }
  return body as SafeLoginResponse;
}

export async function logoutOperator(): Promise<void> {
  await fetch("/api/auth/logout", {
    method: "POST",
    headers: buildClientMutationHeaders({ "X-Correlation-ID": generateCorrelationId() }),
    credentials: "same-origin",
  });
}

export async function fetchCurrentOperator(): Promise<SafeMeResponse | null> {
  const response = await fetch("/api/auth/me", {
    method: "GET",
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    return null;
  }
  return (await response.json()) as SafeMeResponse;
}

export async function fetchBackendHealth(): Promise<HealthResponse | null> {
  const response = await fetch("/api/backend/health", {
    method: "GET",
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    return null;
  }
  return (await response.json()) as HealthResponse;
}

export async function fetchQueue(
  filters: QueueFilters = {},
  signal?: AbortSignal,
): Promise<QueueItemResponse[]> {
  const params = new URLSearchParams();
  if (filters.priority) {
    params.set("priority", filters.priority);
  }
  if (filters.status) {
    params.set("status", filters.status);
  }
  if (filters.category) {
    params.set("category", filters.category);
  }
  if (filters.search && filters.search.trim()) {
    params.set("search", filters.search.trim());
  }
  const qs = params.toString();
  return requestBffJson<QueueItemResponse[]>(
    `/api/backend/queue${qs ? `?${qs}` : ""}`,
    { signal },
  );
}

export async function fetchQueueSummary(signal?: AbortSignal): Promise<QueueSummaryResponse> {
  return requestBffJson<QueueSummaryResponse>("/api/backend/analytics/summary", { signal });
}

export async function fetchCaseDetails(
  caseRef: string,
  signal?: AbortSignal,
): Promise<CaseDetailResponse> {
  return requestBffJson<CaseDetailResponse>(
    `/api/backend/cases/${encodeURIComponent(caseRef)}`,
    { signal },
  );
}

export async function fetchCaseExecutions(
  caseRef: string,
  signal?: AbortSignal,
): Promise<ExternalActionExecutionRead[]> {
  return requestBffJson<ExternalActionExecutionRead[]>(
    `/api/backend/cases/${encodeURIComponent(caseRef)}/executions`,
    { signal },
  );
}

export async function fetchCaseAudit(
  caseRef: string,
  signal?: AbortSignal,
): Promise<AuditLogDetailRead[]> {
  return requestBffJson<AuditLogDetailRead[]>(
    `/api/backend/cases/${encodeURIComponent(caseRef)}/audit`,
    { signal },
  );
}

export async function fetchTenantUsers(
  options: UserListFilters = {},
  signal?: AbortSignal,
): Promise<UserRead[]> {
  const params = new URLSearchParams();
  if (options.role !== undefined) {
    params.set("role", options.role);
  }
  if (options.isActive !== undefined) {
    params.set("is_active", String(options.isActive));
  }
  if (options.limit !== undefined) {
    params.set("limit", String(options.limit));
  }
  if (options.offset !== undefined) {
    params.set("offset", String(options.offset));
  }
  const qs = params.toString();
  return requestBffJson<UserRead[]>(`/api/backend/users${qs ? `?${qs}` : ""}`, { signal });
}

export async function provisionUser(payload: UserCreateRequest): Promise<UserRead> {
  return requestBffJson<UserRead>("/api/backend/users", {
    method: "POST",
    body: payload,
  });
}

export async function fetchAuditLogs(
  filters: AuditLogFilters = {},
  signal?: AbortSignal,
): Promise<AuditLogListResponse> {
  const params = new URLSearchParams();
  if (filters.action && filters.action.trim()) {
    params.set("action", filters.action.trim());
  }
  if (filters.case_id && filters.case_id.trim()) {
    params.set("case_id", filters.case_id.trim());
  }
  if (filters.actor_id && filters.actor_id.trim()) {
    params.set("actor_id", filters.actor_id.trim());
  }
  if (filters.limit !== undefined) {
    params.set("limit", String(filters.limit));
  }
  if (filters.offset !== undefined) {
    params.set("offset", String(filters.offset));
  }
  const qs = params.toString();
  return requestBffJson<AuditLogListResponse>(
    `/api/backend/audit/logs${qs ? `?${qs}` : ""}`,
    { signal },
  );
}

export async function verifyAuditChain(signal?: AbortSignal): Promise<AuditVerificationResponse> {
  return requestBffJson<AuditVerificationResponse>("/api/backend/audit/verify", { signal });
}

export async function assessCase(caseRef: string): Promise<AssessCaseResponse> {
  return requestBffJson<AssessCaseResponse>(
    `/api/backend/cases/${encodeURIComponent(caseRef)}/assess`,
    { method: "POST", body: {} },
  );
}

export async function assignCase(
  caseRef: string,
  payload: CaseAssignRequest,
): Promise<CaseRead> {
  return requestBffJson<CaseRead>(
    `/api/backend/cases/${encodeURIComponent(caseRef)}/assign`,
    { method: "POST", body: payload },
  );
}

export async function updateCaseStatus(
  caseRef: string,
  payload: CaseStatusUpdateRequest,
): Promise<CaseRead> {
  return requestBffJson<CaseRead>(
    `/api/backend/cases/${encodeURIComponent(caseRef)}/status`,
    { method: "POST", body: payload },
  );
}

export async function decideApproval(
  approvalId: string,
  payload: ApprovalDecisionRequest,
): Promise<ApprovalRead> {
  return requestBffJson<ApprovalRead>(
    `/api/backend/approvals/${encodeURIComponent(approvalId)}/decision`,
    { method: "POST", body: payload },
  );
}

export async function executeApproval(
  approvalId: string,
  idempotencyKey: string,
  timeoutSeconds = 5.0,
): Promise<ExternalActionExecutionRead> {
  return requestBffJson<ExternalActionExecutionRead>(
    `/api/backend/approvals/${encodeURIComponent(approvalId)}/execute`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: { timeout_seconds: timeoutSeconds },
    },
  );
}
