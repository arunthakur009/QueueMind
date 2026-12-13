import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { QueueDashboard } from "@/components/queue/QueueDashboard";
import type { QueueItemResponse, QueueSummaryResponse } from "@/lib/types";

const pushMock = vi.fn();
const replaceMock = vi.fn();
let currentSearchParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: pushMock,
    replace: (url: string) => {
      replaceMock(url);
      const qIdx = url.indexOf("?");
      currentSearchParams = new URLSearchParams(qIdx >= 0 ? url.slice(qIdx + 1) : "");
    },
  }),
  useSearchParams: () => currentSearchParams,
}));

function makeQueueItem(overrides: Partial<QueueItemResponse["case"]> & { customer_name?: string | null; risk_types?: string[]; requires_human_review?: boolean }): QueueItemResponse {
  const {
    customer_name = "Lakshmi R.",
    risk_types = ["ELECTRICAL_HAZARD", "FIRE_HAZARD"],
    requires_human_review = true,
    ...caseFields
  } = overrides;
  const caseRef = caseFields.case_reference ?? "CASE-0003";
  const id = caseFields.id ?? "33333333-3333-4333-8333-333333333333";
  return {
    case: {
      id,
      case_reference: caseRef,
      customer_id: "cust-1",
      title: "Geyser sparking & burning smell",
      description: "Safety hazard",
      category: "PRODUCT_SAFETY",
      status: "TRIAGED",
      priority: "P0_CRITICAL",
      assigned_team: "safety_escalation",
      assigned_agent: null,
      product_name: "Water Heater",
      order_reference: null,
      latest_customer_request: "Is it safe to use?",
      first_received_at: "2026-12-12T08:00:00Z",
      last_received_at: "2026-12-12T08:00:00Z",
      resolved_at: null,
      created_at: "2026-12-12T08:00:00Z",
      updated_at: "2026-12-12T08:00:00Z",
      case_messages: [],
      ...caseFields,
    },
    customer_name,
    message_count: 1,
    latest_assessment: {
      id: `assess-${caseRef}`,
      case_id: id,
      priority: caseFields.priority ?? "P0_CRITICAL",
      risk_score: null,
      confidence: 1.0,
      risk_types,
      evidence: [],
      missing_information: ["order_reference"],
      explanation: "Safety hazard override applied.",
      requires_human_review,
      assessed_at: "2026-12-12T08:00:01Z",
    },
  };
}

const SAMPLE_SUMMARY: QueueSummaryResponse = {
  total_cases: 3,
  total_messages: 4,
  by_priority: { P0_CRITICAL: 1, P1_HIGH: 1, P4_LOW: 1 },
  by_category: { PRODUCT_SAFETY: 1, LEGAL: 1, GENERAL: 1 },
  by_status: { TRIAGED: 2, CLOSED: 1 },
  requires_human_review_count: 2,
  pending_approvals_count: 1,
};

function mockQueueFetch(items: QueueItemResponse[], summary: QueueSummaryResponse = SAMPLE_SUMMARY) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.startsWith("/api/backend/queue")) {
      return new Response(JSON.stringify(items), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    if (url === "/api/backend/analytics/summary") {
      return new Response(JSON.stringify(summary), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    throw new Error(`Unexpected URL called by browser: ${url}`);
  });
}

describe("Stage 4 Queue Dashboard", () => {
  beforeEach(() => {
    pushMock.mockReset();
    replaceMock.mockReset();
    currentSearchParams = new URLSearchParams();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("renders initial loading skeleton, queue rows, P0/P1 visual treatment, and BFF-only requests", async () => {
    const p0 = {
      ...makeQueueItem({
        case_reference: "CASE-0003",
        priority: "P0_CRITICAL",
        category: "PRODUCT_SAFETY",
        customer_name: "Lakshmi R.",
      }),
      channels: ["email" as const],
      latest_channel: "email" as const,
      conversation_ref: "<thread-lakshmi@example.com>",
      customer_identity_verified: true,
      has_attachments: true,
      attachment_count: 1,
    };
    const p1 = {
      ...makeQueueItem({
        id: "44444444-4444-4444-8444-444444444444",
        case_reference: "CASE-0007",
        priority: "P1_HIGH",
        category: "LEGAL",
        title: "Law firm notice regarding washing machine",
        customer_name: "Law Firm LLP",
        risk_types: ["LEGAL_EXPOSURE"],
      }),
      channels: ["x" as const],
      latest_channel: "x" as const,
      customer_identity_verified: false,
      has_attachments: false,
      attachment_count: 0,
    };

    const fetchSpy = mockQueueFetch([p0, p1]);
    render(<QueueDashboard />);

    expect(screen.getByTestId("queue-loading-skeleton")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByTestId("queue-row-CASE-0003")).toBeInTheDocument();
    });

    expect(screen.getByTestId("summary-matching-cases")).toHaveTextContent("2");
    expect(screen.getByTestId("summary-open-cases")).toHaveTextContent("2");
    expect(screen.getByTestId("summary-critical-high")).toHaveTextContent("2");
    expect(screen.getByTestId("p0-safety-banner")).toHaveTextContent("CASE-0003");
    expect(screen.getByTestId("priority-badge-CASE-0003")).toHaveClass("bg-red-600");
    expect(screen.getByTestId("priority-badge-CASE-0007")).toHaveClass("bg-orange-100");
    expect(screen.getByTestId("queue-channels-CASE-0003")).toHaveTextContent("Email");
    expect(screen.getByTestId("queue-channels-CASE-0003")).toHaveTextContent("Attachments (1)");
    expect(screen.getByTestId("queue-channels-CASE-0003")).toHaveTextContent(
      "Thread: <thread-lakshmi@example.com>",
    );
    expect(screen.getByTestId("identity-badge-CASE-0003")).toHaveTextContent("Verified ID");
    expect(screen.getByTestId("queue-channels-CASE-0007")).toHaveTextContent("X (Twitter)");
    expect(screen.getByTestId("identity-badge-CASE-0007")).toHaveTextContent("Unverified ID");

    for (const [url] of fetchSpy.mock.calls) {
      expect(String(url)).toMatch(/^\/api\/backend\//);
    }
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it("supports priority, status, category filtering, debounced search, clear filters, and case navigation", async () => {
    const p0 = makeQueueItem({ case_reference: "CASE-0003" });
    const fetchSpy = mockQueueFetch([p0]);

    const { rerender } = render(<QueueDashboard />);
    await waitFor(() => expect(screen.getByTestId("queue-row-CASE-0003")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Priority"), { target: { value: "P1_HIGH" } });
    expect(replaceMock).toHaveBeenCalledWith("/?priority=P1_HIGH");
    rerender(<QueueDashboard />);
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        "/api/backend/queue?priority=P1_HIGH",
        expect.any(Object),
      ),
    );

    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "ESCALATED" } });
    rerender(<QueueDashboard />);
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        "/api/backend/queue?priority=P1_HIGH&status=ESCALATED",
        expect.any(Object),
      ),
    );

    fireEvent.change(screen.getByLabelText("Category"), { target: { value: "LEGAL" } });
    rerender(<QueueDashboard />);
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        "/api/backend/queue?priority=P1_HIGH&status=ESCALATED&category=LEGAL",
        expect.any(Object),
      ),
    );

    vi.useFakeTimers();
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "washing" } });
    await act(async () => {
      vi.advanceTimersByTime(350);
    });
    vi.useRealTimers();
    rerender(<QueueDashboard />);
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("search=washing"),
        expect.any(Object),
      ),
    );

    fireEvent.click(screen.getByTestId("queue-row-CASE-0003"));
    expect(pushMock).toHaveBeenCalledWith(
      expect.stringMatching(/^\/cases\/CASE-0003\?from=/),
    );

    fireEvent.click(screen.getByRole("button", { name: "Clear all filters" }));
    expect(replaceMock).toHaveBeenCalledWith("/");
  });

  it("paginates multi-page queue results cleanly", async () => {
    const manyItems = Array.from({ length: 12 }, (_, idx) =>
      makeQueueItem({
        id: `00000000-0000-4000-8000-${String(idx + 1).padStart(12, "0")}`,
        case_reference: `CASE-00${String(idx + 1).padStart(2, "0")}`,
        priority: "P3_NORMAL",
        category: "GENERAL",
        risk_types: [],
      }),
    );
    mockQueueFetch(manyItems, { ...SAMPLE_SUMMARY, total_cases: 12 });

    const { rerender } = render(<QueueDashboard />);
    await waitFor(() => expect(screen.getByTestId("queue-page-indicator")).toHaveTextContent("Page 1 of 2"));
    expect(screen.getByTestId("queue-row-CASE-0001")).toBeInTheDocument();
    expect(screen.queryByTestId("queue-row-CASE-0011")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    rerender(<QueueDashboard />);
    await waitFor(() => expect(screen.getByTestId("queue-page-indicator")).toHaveTextContent("Page 2 of 2"));
    expect(screen.getByTestId("queue-row-CASE-0011")).toBeInTheDocument();
  });

  it("renders empty state and recoverable error state", async () => {
    mockQueueFetch([], { ...SAMPLE_SUMMARY, total_cases: 0 });
    render(<QueueDashboard />);
    await waitFor(() => expect(screen.getByTestId("queue-empty-state")).toBeInTheDocument());

    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Backend database unreachable" }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Refresh queue" }));
    await waitFor(() => expect(screen.getByTestId("queue-error-banner")).toHaveTextContent("HTTP 503"));
  });
});
