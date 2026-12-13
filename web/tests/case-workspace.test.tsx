import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CaseWorkspace } from "@/components/cases/CaseWorkspace";
import type {
  AuditLogDetailRead,
  CaseDetailResponse,
  ExternalActionExecutionRead,
  OperatorPrincipal,
  UserRead,
} from "@/lib/types";

let mockFromParam: string | null = "priority=P0_CRITICAL";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(mockFromParam ? `from=${encodeURIComponent(mockFromParam)}` : ""),
}));

const MANAGER_PRINCIPAL: OperatorPrincipal = {
  user_id: "aaaaaaaa-0000-4000-8000-000000000001",
  tenant_id: "tttttttt-0000-4000-8000-000000000001",
  tenant_slug: "default",
  username: "manager_1",
  display_name: "Maya Manager",
  role: "support_manager",
};

const AGENT_PRINCIPAL: OperatorPrincipal = {
  user_id: "aaaaaaaa-0000-4000-8000-000000000002",
  tenant_id: "tttttttt-0000-4000-8000-000000000001",
  tenant_slug: "default",
  username: "agent_1",
  display_name: "Alex Agent",
  role: "support_agent",
};

const CASE_UUID = "33333333-3333-4333-8333-333333333333";
const APPROVAL_UUID = "99999999-9999-4999-8999-999999999999";

function makeDetail(overrides?: Partial<CaseDetailResponse>): CaseDetailResponse {
  return {
    case: {
      id: CASE_UUID,
      case_reference: "CASE-0003",
      customer_id: "cust-3",
      title: "Geyser sparking & burning smell",
      description: "Customer reports electrical sparking and burning odor.",
      category: "PRODUCT_SAFETY",
      status: "ESCALATED",
      priority: "P0_CRITICAL",
      assigned_team: "safety_escalation",
      assigned_agent: null,
      product_name: "Instant Geyser",
      order_reference: null,
      latest_customer_request: "Confirm safety and arrange inspection",
      first_received_at: "2026-12-12T08:00:00Z",
      last_received_at: "2026-12-12T08:10:00Z",
      resolved_at: null,
      created_at: "2026-12-12T08:00:00Z",
      updated_at: "2026-12-12T08:10:00Z",
      case_messages: [],
    },
    customer: {
      id: "cust-3",
      display_name: "Lakshmi R.",
      email: null,
      phone: null,
      created_at: "2026-12-12T08:00:00Z",
      updated_at: "2026-12-12T08:00:00Z",
      identities: [
        {
          id: "id-1",
          customer_id: "cust-3",
          channel: "website_chat",
          external_identifier: "chat-guest-3",
          verified: false,
          created_at: "2026-12-12T08:00:00Z",
        },
        {
          id: "id-2",
          customer_id: "cust-3",
          channel: "email",
          external_identifier: "lakshmi@example.com",
          verified: true,
          created_at: "2026-12-12T08:05:00Z",
        },
      ],
    },
    // Intentionally out-of-order to verify client chronological sorting
    messages: [
      {
        relationship_type: "FOLLOW_UP",
        linked_at: "2026-12-12T08:10:00Z",
        message: {
          id: "msg-2",
          channel: "email",
          external_message_id: null,
          customer_id: "cust-3",
          sender_name: "Lakshmi R.",
          sender_identifier: "lakshmi@example.com",
          raw_text: "Second follow-up with notice attached.",
          language: "en",
          received_at: "2026-12-12T08:10:00Z",
          metadata: { note: "synthetic timestamp" },
          attachments: [{ filename: "legal_notice.pdf", content_type: "application/pdf" }],
          created_at: "2026-12-12T08:10:00Z",
        },
      },
      {
        relationship_type: "PRIMARY",
        linked_at: "2026-12-12T08:00:00Z",
        message: {
          id: "msg-1",
          channel: "website_chat",
          external_message_id: null,
          customer_id: "cust-3",
          sender_name: "Lakshmi R.",
          sender_identifier: null,
          raw_text: "First message: geyser making sparking sound and burning smell",
          language: "en",
          received_at: "2026-12-12T08:00:00Z",
          metadata: {},
          attachments: [],
          created_at: "2026-12-12T08:00:00Z",
        },
      },
    ],
    assessments: [
      {
        id: "assess-1",
        case_id: CASE_UUID,
        priority: "P0_CRITICAL",
        risk_score: null,
        confidence: 1.0,
        risk_types: ["ELECTRICAL_HAZARD", "FIRE_HAZARD"],
        evidence: [{ text: "sparking sound", source: "customer_message", risk_type: "ELECTRICAL_HAZARD" }],
        missing_information: ["order_reference", "product_model"],
        explanation: "P0 safety override triggered for electrical sparking and burning smell.",
        requires_human_review: true,
        assessed_at: "2026-12-12T08:01:00Z",
      },
    ],
    approvals: [
      {
        id: APPROVAL_UUID,
        case_id: CASE_UUID,
        action_type: "refund_request",
        proposed_action: { amount: 2499, currency: "INR" },
        status: "PENDING",
        requested_by: "queuemind-operations-agent",
        reviewed_by: null,
        reviewer_comment: null,
        created_at: "2026-12-12T08:12:00Z",
        reviewed_at: null,
      },
    ],
    ...overrides,
  };
}

const SAMPLE_USERS: UserRead[] = [
  {
    id: MANAGER_PRINCIPAL.user_id,
    tenant_id: MANAGER_PRINCIPAL.tenant_id,
    username: "manager_1",
    display_name: "Maya Manager",
    role: "support_manager",
    is_active: true,
    created_at: "2026-12-12T00:00:00Z",
  },
  {
    id: AGENT_PRINCIPAL.user_id,
    tenant_id: AGENT_PRINCIPAL.tenant_id,
    username: "agent_1",
    display_name: "Alex Agent",
    role: "support_agent",
    is_active: true,
    created_at: "2026-12-12T00:00:00Z",
  },
];

const SAMPLE_AUDIT: AuditLogDetailRead[] = [
  {
    id: "audit-1",
    tenant_id: MANAGER_PRINCIPAL.tenant_id,
    case_id: CASE_UUID,
    actor_type: "SYSTEM",
    actor_id: "intelligence.engine",
    action: "RISK_ASSESSED",
    target_type: "case",
    target_id: "CASE-0003",
    details: { priority: "P0_CRITICAL", authorization: "should-redact" },
    sequence_number: 1,
    prev_hash: null,
    record_hash: "abcdef1234567890abcdef",
    created_at: "2026-12-12T08:01:00Z",
  },
];

describe("Stage 4 Case Workspace", () => {
  beforeEach(() => {
    mockFromParam = "priority=P0_CRITICAL";
    document.cookie = "qm_csrf=stage4-csrf-token; path=/";
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  function setupMockWorkspaceFetch(detail: CaseDetailResponse = makeDetail(), executions: ExternalActionExecutionRead[] = []) {
    return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/backend/cases/CASE-0003") {
        return new Response(JSON.stringify(detail), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/executions") {
        return new Response(JSON.stringify(executions), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/audit") {
        return new Response(JSON.stringify(SAMPLE_AUDIT), { status: 200 });
      }
      if (url.startsWith("/api/backend/users")) {
        return new Response(JSON.stringify(SAMPLE_USERS), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: `Unhandled ${url}` }), { status: 404 });
    });
  }

  it("renders case overview, verified vs unverified identity, chronological messages, attachment metadata notice, P0 safety override, and redacted audit events", async () => {
    setupMockWorkspaceFetch();
    render(<CaseWorkspace caseRef="CASE-0003" principalOverride={MANAGER_PRINCIPAL} />);

    expect(screen.getByTestId("case-workspace-skeleton")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("case-header-priority")).toHaveTextContent("P0 Critical Safety"));

    expect(screen.getByRole("link", { name: /Back to Queue/i })).toHaveAttribute(
      "href",
      "/?priority=P0_CRITICAL",
    );
    expect(screen.getByTestId("case-latest-request")).toHaveTextContent("Confirm safety");
    expect(screen.getByTestId("customer-identities-list")).toHaveTextContent("Unverified");
    expect(screen.getByTestId("customer-identities-list")).toHaveTextContent("Verified");

    expect(screen.getByTestId("conversation-message-0")).toHaveTextContent("First message");
    expect(screen.getByTestId("conversation-message-1")).toHaveTextContent("Second follow-up");
    expect(screen.getByTestId("conversation-message-1")).toHaveTextContent(
      "Document content has not been extracted",
    );

    expect(screen.getByTestId("safety-override-banner")).toHaveTextContent("P0 Safety Override Active");
    expect(screen.getByTestId("assessment-risk-types")).toHaveTextContent("Electrical Hazard");

    const auditBlock = screen.getByTestId("case-audit-events");
    expect(auditBlock).toHaveTextContent("RISK_ASSESSED");
    expect(auditBlock).toHaveTextContent("[REDACTED]");
    expect(auditBlock).not.toHaveTextContent("should-redact");
  });

  it("submits assignment with CSRF header for manager and locks/surfaces RBAC restrictions for support_agent", async () => {
    const fetchSpy = setupMockWorkspaceFetch();
    fetchSpy.mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/backend/cases/CASE-0003/assign" && init?.method === "POST") {
        const headers = new Headers(init.headers);
        expect(headers.get("X-CSRF-Token")).toBe("stage4-csrf-token");
        return new Response(JSON.stringify({ ...makeDetail().case, assigned_agent: "agent_1" }), {
          status: 200,
        });
      }
      if (url === "/api/backend/cases/CASE-0003") {
        return new Response(JSON.stringify(makeDetail()), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/executions") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/audit") {
        return new Response(JSON.stringify(SAMPLE_AUDIT), { status: 200 });
      }
      if (url.startsWith("/api/backend/users")) {
        return new Response(JSON.stringify(SAMPLE_USERS), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const { unmount } = render(
      <CaseWorkspace caseRef="CASE-0003" principalOverride={MANAGER_PRINCIPAL} />,
    );
    await waitFor(() => expect(screen.getByLabelText("Assigned Operator")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Assigned Operator"), { target: { value: "agent_1" } });
    fireEvent.click(screen.getByRole("button", { name: "Update Assignment" }));
    await waitFor(() => expect(screen.getByTestId("assignment-success")).toHaveTextContent("updated"));
    unmount();

    vi.restoreAllMocks();
    setupMockWorkspaceFetch();
    render(<CaseWorkspace caseRef="CASE-0003" principalOverride={AGENT_PRINCIPAL} />);
    await waitFor(() => expect(screen.getByTestId("assignment-rbac-notice")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Update Assignment" })).toBeDisabled();
  });

  it("requires closure reason for P0/P1/escalated cases, sends expected_status, handles 409 conflict, and handles approval decisions", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/backend/cases/CASE-0003") {
        return new Response(JSON.stringify(makeDetail()), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/executions") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/audit") {
        return new Response(JSON.stringify(SAMPLE_AUDIT), { status: 200 });
      }
      if (url.startsWith("/api/backend/users")) {
        return new Response(JSON.stringify(SAMPLE_USERS), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/status" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        expect(body.expected_status).toBe("ESCALATED");
        if (body.status === "CLOSED") {
          return new Response(JSON.stringify({ detail: "Case status changed concurrently." }), {
            status: 409,
          });
        }
        return new Response(JSON.stringify({ ...makeDetail().case, status: body.status }), {
          status: 200,
        });
      }
      if (url === `/api/backend/approvals/${APPROVAL_UUID}/decision` && init?.method === "POST") {
        const headers = new Headers(init.headers);
        expect(headers.get("X-CSRF-Token")).toBe("stage4-csrf-token");
        return new Response(
          JSON.stringify({ ...makeDetail().approvals[0], status: "APPROVED", reviewed_by: "manager_1" }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(<CaseWorkspace caseRef="CASE-0003" principalOverride={MANAGER_PRINCIPAL} />);
    await waitFor(() => expect(screen.getByLabelText("Transition To")).toBeInTheDocument());

    // Missing reason validation on RESOLVED for P0/ESCALATED
    fireEvent.change(screen.getByLabelText("Transition To"), { target: { value: "RESOLVED" } });
    fireEvent.click(screen.getByRole("button", { name: "Update Status" }));
    expect(screen.getByTestId("status-error")).toHaveTextContent("reason is required");

    // 409 Conflict handling on CLOSED with reason provided
    fireEvent.change(screen.getByLabelText("Transition To"), { target: { value: "CLOSED" } });
    fireEvent.change(screen.getByLabelText(/Reason/i), { target: { value: "Safety inspection done" } });
    fireEvent.click(screen.getByRole("button", { name: "Update Status" }));
    await waitFor(() => expect(screen.getByTestId("status-error")).toHaveTextContent("Conflict (409)"));
    expect(screen.getByRole("button", { name: "Reload Latest Case State" })).toBeInTheDocument();

    // Valid transition
    fireEvent.change(screen.getByLabelText("Transition To"), { target: { value: "IN_PROGRESS" } });
    fireEvent.click(screen.getByRole("button", { name: "Update Status" }));
    await waitFor(() => expect(screen.getByTestId("status-success")).toHaveTextContent("In Progress"));

    // Approval decision
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(screen.getByTestId("approval-feedback")).toHaveTextContent("APPROVED"));
    expect(fetchSpy).toHaveBeenCalled();
  });

  it("handles 404 cross-tenant case lookup cleanly without leaking unrelated tenant state", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Case 'CASE-9999' not found." }), { status: 404 }),
    );
    render(<CaseWorkspace caseRef="CASE-9999" principalOverride={MANAGER_PRINCIPAL} />);

    await waitFor(() => expect(screen.getByTestId("case-workspace-error")).toHaveTextContent("HTTP 404"));
  });

  it("blocks self-approval in UI and sends Idempotency-Key + X-CSRF-Token when executing approved actions", async () => {
    const approvedDetail = makeDetail({
      approvals: [
        {
          id: APPROVAL_UUID,
          case_id: CASE_UUID,
          action_type: "refund_request",
          proposed_action: { amount: 2499 },
          status: "APPROVED",
          requested_by: "agent_1",
          reviewed_by: "manager_1",
          reviewer_comment: "Approved",
          created_at: "2026-12-12T08:12:00Z",
          reviewed_at: "2026-12-12T08:15:00Z",
        },
        {
          id: "88888888-8888-4888-8888-888888888888",
          case_id: CASE_UUID,
          action_type: "order_cancellation",
          proposed_action: { order: "88213" },
          status: "PENDING",
          requested_by: "manager_1",
          reviewed_by: null,
          reviewer_comment: null,
          created_at: "2026-12-12T08:16:00Z",
          reviewed_at: null,
        },
      ],
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/backend/cases/CASE-0003") {
        return new Response(JSON.stringify(approvedDetail), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/executions") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/audit") {
        return new Response(JSON.stringify(SAMPLE_AUDIT), { status: 200 });
      }
      if (url.startsWith("/api/backend/users")) {
        return new Response(JSON.stringify(SAMPLE_USERS), { status: 200 });
      }
      if (url === `/api/backend/approvals/${APPROVAL_UUID}/execute` && init?.method === "POST") {
        const headers = new Headers(init.headers);
        expect(headers.get("X-CSRF-Token")).toBe("stage4-csrf-token");
        expect(headers.get("Idempotency-Key")).toMatch(/^ui-/);
        return new Response(
          JSON.stringify({
            id: "exec-1",
            tenant_id: MANAGER_PRINCIPAL.tenant_id,
            case_id: CASE_UUID,
            approval_id: APPROVAL_UUID,
            adapter_name: "mock_refund_adapter",
            action_type: "refund_request",
            idempotency_key: headers.get("Idempotency-Key"),
            status: "EXECUTION_SUCCEEDED",
            initiated_by: "manager_1",
            request_payload: {},
            response_payload: { mock: true },
            error_message: null,
            created_at: "2026-12-12T08:17:00Z",
            completed_at: "2026-12-12T08:17:01Z",
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(<CaseWorkspace caseRef="CASE-0003" principalOverride={MANAGER_PRINCIPAL} />);
    await waitFor(() =>
      expect(screen.getByText(/Self-approval is blocked by governance policy/i)).toBeInTheDocument(),
    );
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Execute Approved Action/i }));
    await waitFor(() =>
      expect(screen.getByTestId("approval-feedback")).toHaveTextContent("EXECUTION_SUCCEEDED"),
    );
  });

  it("preserves backend 403 error on status update without pretending update succeeded", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/backend/cases/CASE-0003") {
        return new Response(JSON.stringify(makeDetail({ case: { ...makeDetail().case, priority: "P3_NORMAL", status: "TRIAGED" } })), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/executions") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/audit") {
        return new Response(JSON.stringify(SAMPLE_AUDIT), { status: 200 });
      }
      if (url === "/api/backend/cases/CASE-0003/status" && init?.method === "POST") {
        return new Response(
          JSON.stringify({ detail: "Forbidden by backend RBAC policy" }),
          { status: 403 },
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(<CaseWorkspace caseRef="CASE-0003" principalOverride={AGENT_PRINCIPAL} />);
    await waitFor(() => expect(screen.getByLabelText("Transition To")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Update Status" }));
    await waitFor(() =>
      expect(screen.getByTestId("status-error")).toHaveTextContent("Permission denied (403)"),
    );
    expect(screen.queryByTestId("status-success")).not.toBeInTheDocument();
  });
});
