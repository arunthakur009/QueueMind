import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ResponseDraftWorkspace } from "@/components/cases/ResponseDraftWorkspace";
import type {
  CaseRead,
  ResponseDraftRead,
  VerificationFindingResponse,
} from "@/lib/types";

const sendEveMock = vi.fn(async () => ({ sessionId: "sess_s3", deliveryId: "del_s3" }));

vi.mock("eve/react", async () => {
  const actual = await vi.importActual<typeof import("eve/react")>("eve/react");
  return {
    ...actual,
    useEveAgent: () => ({
      messages: [],
      agents: {},
      view: {},
      events: [],
      session: undefined,
      status: "idle",
      error: undefined,
      send: sendEveMock,
      respond: vi.fn(),
      cancel: vi.fn(),
      prewarm: vi.fn(),
      resume: vi.fn(),
      follow: vi.fn(),
      clear: vi.fn(),
      compact: vi.fn(),
      end: vi.fn(),
      newSession: vi.fn(),
    }),
  };
});

const SAMPLE_CASE: CaseRead = {
  id: "44444444-4444-4444-8444-444444444444",
  case_reference: "CASE-0004",
  customer_id: "cust-4",
  title: "Refund status dispute",
  description: "Customer asks if refund #778899 reached bank.",
  category: "REFUND",
  status: "AWAITING_APPROVAL",
  priority: "P2_ELEVATED",
  assigned_team: "refunds_billing",
  assigned_agent: null,
  product_name: "Air Purifier",
  order_reference: "778899",
  latest_customer_request: "Confirm whether refund reached my bank",
  first_received_at: "2026-12-12T08:00:00Z",
  last_received_at: "2026-12-12T08:05:00Z",
  resolved_at: null,
  created_at: "2026-12-12T08:00:00Z",
  updated_at: "2026-12-12T08:05:00Z",
  case_messages: [],
};

const SAMPLE_VERIFICATIONS: VerificationFindingResponse[] = [
  {
    status: "unverified",
    verification_type: "refund",
    case_reference: "CASE-0004",
    evidence_summary: "Mock record does not confirm bank receipt.",
    evidence_source: "mock_refund_adapter",
    evidence_timestamp: "2026-12-12T08:04:00Z",
    is_mock_source: true,
    source_mode: "mock_adapter",
    customer_claim_summary: "Did my refund reach bank?",
    company_record_summary: null,
    limitations: ["Live banking gateway not connected."],
    missing_information: ["bank_settlement_confirmation"],
  },
];

function makeDraft(overrides: Partial<ResponseDraftRead> = {}): ResponseDraftRead {
  return {
    id: "dddddddd-0000-4000-8000-000000000001",
    draft_id: "dddddddd-0000-4000-8000-000000000001",
    tenant_id: "tttttttt-0000-4000-8000-000000000001",
    case_id: SAMPLE_CASE.id,
    case_reference: "CASE-0004",
    version: 1,
    status: "PENDING_APPROVAL",
    channel: "email",
    detected_language: "en",
    language: "en",
    intent_summary: "Confirm refund vs bank receipt",
    customer_sentiment: "FRUSTRATED",
    response_type: "REFUND_PROPOSAL",
    original_text: "Pending manager approval, we cannot confirm bank receipt yet.",
    response_text: "Pending manager approval, we cannot confirm bank receipt yet.",
    approved_text: null,
    evidence_references: [
      {
        ref_id: "verification:refund",
        provenance: "unverified_external_claim",
        source_label: "mock_refund_adapter",
        summary: "Mock record does not confirm bank settlement.",
        is_mock_source: true,
      },
      {
        ref_id: "case:CASE-0004",
        provenance: "ai_inference",
        source_label: "Case",
        summary: "CASE-0004",
        is_mock_source: false,
      },
    ],
    claims: [],
    resolution_proposal: {
      proposed_action: "REFUND",
      reason: "Manager review of billing vs bank settlement",
      relevant_evidence: ["verification:refund"],
      preconditions: ["Manager approval"],
      customer_intent: "Refund confirmation",
      expected_operator_role: "support_manager",
      requires_approval: true,
      unresolved_uncertainty: ["bank_settlement_confirmation"],
      proposed_payload: { order_reference: "778899" },
    },
    policy_validation: {
      valid: true,
      violations: [],
      warnings: [],
      requires_human_review: true,
      requires_approval: true,
      required_role: "support_manager",
      initial_status: "PENDING_APPROVAL",
      reasons: ["sensitive_response_type_REFUND_PROPOSAL"],
    },
    missing_information: ["bank_settlement_confirmation"],
    safety_escalation: false,
    requires_human_review: true,
    requires_approval: true,
    confidence: 0.72,
    stale: false,
    stale_reason: null,
    approval_id: "aaaaaaaa-1111-4111-8111-111111111111",
    approval_status: "PENDING",
    model_metadata: { is_mock: true },
    created_by: "response_drafting_specialist",
    reviewed_by: null,
    reviewed_at: null,
    review_comment: null,
    created_at: "2026-12-12T08:06:00Z",
    updated_at: "2026-12-12T08:06:00Z",
    deliveries: [],
    ...overrides,
  };
}

describe("Stage 3 ResponseDraftWorkspace", () => {
  beforeEach(() => {
    sendEveMock.mockClear();
    document.cookie = "qm_csrf=s3-csrf-token; path=/";
  });

  it("renders verification provenance, non-executing proposal notice, and blocks support_agent or self-approval", () => {
    render(
      <ResponseDraftWorkspace
        caseData={SAMPLE_CASE}
        drafts={[makeDraft()]}
        draftsError={null}
        verifications={SAMPLE_VERIFICATIONS}
        operatorUsername="agent_1"
        operatorRole="support_agent"
        onUpdated={async () => {}}
      />,
    );

    expect(screen.getByTestId("verification-card-refund")).toHaveTextContent("Mock Source");
    expect(screen.getByTestId("draft-resolution-proposal")).toHaveTextContent("Proposal Only — Not Executed");
    expect(screen.getByTestId("draft-evidence-provenance")).toHaveTextContent("Unverified External Claim");
    expect(screen.getByTestId("draft-evidence-provenance")).toHaveTextContent("AI Inference");
    expect(screen.getByTestId("approve-draft-button")).toBeDisabled();
    expect(screen.getByTestId("draft-rbac-notice")).toHaveTextContent("requires support_manager, ops_lead, or admin");
  });

  it("allows editing with CSRF, blocks creator self-approval, and simulates delivery from approved draft", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/edit") && init?.method === "POST") {
        expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("s3-csrf-token");
        return new Response(
          JSON.stringify(
            makeDraft({
              status: "EDITED",
              response_text: "Updated clarified message.",
              updated_at: "2026-12-12T08:07:00Z",
            }),
          ),
          { status: 200 },
        );
      }
      if (url.endsWith("/deliver") && init?.method === "POST") {
        const headers = new Headers(init.headers);
        expect(headers.get("X-CSRF-Token")).toBe("s3-csrf-token");
        expect(headers.get("Idempotency-Key")).toMatch(/^draft-deliver-/);
        return new Response(
          JSON.stringify({
            id: "del-1",
            tenant_id: SAMPLE_CASE.id,
            case_id: SAMPLE_CASE.id,
            draft_id: "dddddddd-0000-4000-8000-000000000001",
            channel: "email",
            adapter_name: "mock_email_delivery",
            idempotency_key: headers.get("Idempotency-Key"),
            status: "DELIVERY_SUCCEEDED",
            is_simulated: true,
            initiated_by: "mgr_2",
            delivered_text: "Approved message.",
            request_payload: {},
            response_payload: { simulated: true, real_message_sent: false },
            external_reference: "SIM-EMAIL-dddddddd",
            error_message: null,
            created_at: "2026-12-12T08:08:00Z",
            completed_at: "2026-12-12T08:08:00Z",
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    const onUpdated = vi.fn(async () => {});
    const { rerender } = render(
      <ResponseDraftWorkspace
        caseData={SAMPLE_CASE}
        drafts={[makeDraft({ created_by: "mgr_1" })]}
        draftsError={null}
        verifications={SAMPLE_VERIFICATIONS}
        operatorUsername="mgr_1"
        operatorRole="support_manager"
        onUpdated={onUpdated}
      />,
    );

    // Creator mgr_1 cannot self-approve
    expect(screen.getByTestId("draft-self-approval-notice")).toBeInTheDocument();
    expect(screen.getByTestId("approve-draft-button")).toBeDisabled();

    // Edit draft
    fireEvent.change(screen.getByTestId("draft-editor-textarea"), {
      target: { value: "Updated clarified message." },
    });
    fireEvent.click(screen.getByTestId("save-draft-edit-button"));
    await waitFor(() => expect(onUpdated).toHaveBeenCalledTimes(1));

    // Rerender with APPROVED draft & different manager mgr_2 -> can simulate delivery
    rerender(
      <ResponseDraftWorkspace
        caseData={SAMPLE_CASE}
        drafts={[
          makeDraft({
            status: "APPROVED",
            response_text: "Approved message.",
            approved_text: "Approved message.",
            created_by: "mgr_1",
            reviewed_by: "mgr_2",
            updated_at: "2026-12-12T08:07:30Z",
          }),
        ]}
        draftsError={null}
        verifications={SAMPLE_VERIFICATIONS}
        operatorUsername="mgr_2"
        operatorRole="support_manager"
        onUpdated={onUpdated}
      />,
    );

    fireEvent.click(screen.getByTestId("simulate-delivery-button"));
    await waitFor(() => expect(onUpdated).toHaveBeenCalledTimes(2));
    expect(screen.getByTestId("draft-action-success")).toHaveTextContent(
      "No real external message was transmitted",
    );
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });

  it("displays stale/superseded warning banner and triggers native Eve drafting on button click", async () => {
    const onUpdated = vi.fn(async () => {});
    render(
      <ResponseDraftWorkspace
        caseData={SAMPLE_CASE}
        drafts={[
          makeDraft({
            status: "SUPERSEDED",
            stale: true,
            stale_reason: "Customer withdrew cancellation request.",
          }),
        ]}
        draftsError={null}
        verifications={[]}
        operatorUsername="mgr_2"
        operatorRole="support_manager"
        onUpdated={onUpdated}
      />,
    );

    expect(screen.getByTestId("draft-stale-banner")).toHaveTextContent("Customer withdrew cancellation request");
    expect(screen.queryByTestId("approve-draft-button")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("draft-via-eve-button"));
    await waitFor(() => expect(sendEveMock).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(onUpdated).toHaveBeenCalledTimes(1));
  });
});
