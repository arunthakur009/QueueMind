import { act } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { emptySessionView, foldEvents } from "eve/events";
import type { UseEveAgentOptions, UseEveAgentReturn } from "eve/react";
import { AssistantWorkspace } from "@/components/assistant/AssistantWorkspace";
import type { OperatorPrincipal } from "@/lib/types";

const useEveAgentMock = vi.fn<(options?: UseEveAgentOptions) => UseEveAgentReturn>();

vi.mock("eve/react", async () => {
  const actual = await vi.importActual<typeof import("eve/react")>("eve/react");
  return {
    ...actual,
    useEveAgent: (options?: UseEveAgentOptions) => useEveAgentMock(options),
  };
});

const OP_ALICE: OperatorPrincipal = {
  user_id: "aaaaaaaa-0000-4000-8000-000000000001",
  tenant_id: "tttttttt-0000-4000-8000-000000000001",
  tenant_slug: "acme",
  username: "ops_alice",
  display_name: "Alice Ops",
  role: "ops_lead",
};

const OP_BOB_TENANT_B: OperatorPrincipal = {
  user_id: "bbbbbbbb-0000-4000-8000-000000000002",
  tenant_id: "tttttttt-0000-4000-8000-000000000002",
  tenant_slug: "beta",
  username: "ops_bob",
  display_name: "Bob Beta",
  role: "ops_lead",
};

function makeAgentReturn(overrides: Partial<UseEveAgentReturn> = {}): UseEveAgentReturn {
  return {
    messages: [],
    agents: {},
    view: emptySessionView(),
    events: [],
    session: undefined,
    status: "idle",
    error: undefined,
    send: vi.fn(async () => ({ sessionId: "sess_1", deliveryId: "del_1" }) as never),
    respond: vi.fn(async () => ({ sessionId: "sess_1", deliveryId: "del_2" }) as never),
    cancel: vi.fn(async () => ({ sessionId: "sess_1", deliveryId: "del_cancel" }) as never),
    prewarm: vi.fn(async () => {}),
    resume: vi.fn(async () => {}),
    follow: vi.fn(),
    clear: vi.fn(async () => ({}) as never),
    compact: vi.fn(async () => ({}) as never),
    end: vi.fn(async () => ({}) as never),
    newSession: vi.fn(),
    ...overrides,
  };
}

describe("Stage 5 Deliverable A — Eve Assistant (mocked Eve client)", () => {
  beforeEach(() => {
    useEveAgentMock.mockReset();
    window.localStorage.clear();
    window.sessionStorage.clear();
    document.cookie = "qm_csrf=assistant-csrf-123; path=/";
  });

  it("initializes useEveAgent against /api proxy with CSRF header, submits prompts, and stores zero JWTs", async () => {
    const sendSpy = vi.fn(async () => ({ sessionId: "sess_1", deliveryId: "del_1" }) as never);
    useEveAgentMock.mockReturnValue(makeAgentReturn({ send: sendSpy }));

    render(<AssistantWorkspace principalOverride={OP_ALICE} />);

    const initOpts = useEveAgentMock.mock.calls[0]?.[0];
    expect(initOpts?.baseUrl).toBe("/api");
    expect(typeof initOpts?.headers).toBe("function");
    const resolvedHeaders = await (initOpts?.headers as () => Record<string, string>)();
    expect(resolvedHeaders["X-CSRF-Token"]).toBe("assistant-csrf-123");
    expect(resolvedHeaders["Authorization"]).toBeUndefined();

    fireEvent.change(screen.getByLabelText("Assistant message"), {
      target: { value: "Which case is most urgent?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(sendSpy).toHaveBeenCalledWith("Which case is most urgent?"));
    expect(window.localStorage.length).toBe(0);
  });

  it("renders streaming messages, timestamps from Eve events, tool badges, error recovery, and cancellation", async () => {
    const cancelSpy = vi.fn(async () => ({}) as never);
    const sendSpy = vi.fn(async () => ({}) as never);

    const viewWithActiveTurn = foldEvents(emptySessionView(), [
      {
        type: "turn.started",
        scope: { turnId: "turn-1" },
        data: { turnId: "turn-1", deliveries: [] },
        meta: { at: "2026-12-13T10:00:00Z", position: { line: 0, index: 0 } },
      } as never,
    ]);

    useEveAgentMock.mockReturnValue(
      makeAgentReturn({
        status: "busy",
        view: viewWithActiveTurn,
        session: { sessionId: "sess_abc123", streamIndex: 2 },
        cancel: cancelSpy,
        send: sendSpy,
        error: new Error("Temporary failure with Bearer aaa.bbb.ccc leaked"),
        events: [
          {
            type: "turn.started",
            scope: { turnId: "turn-1" },
            data: {},
            meta: { at: "2026-12-13T10:00:00Z", position: { line: 0, index: 0 } },
          } as never,
        ],
        messages: [
          {
            id: "m1",
            role: "user",
            metadata: { turnId: "turn-1", status: "complete" },
            parts: [{ type: "text", text: "Check P0 cases" }],
          },
          {
            id: "m2",
            role: "assistant",
            metadata: { turnId: "turn-1", status: "streaming" },
            parts: [
              {
                type: "tool",
                callId: "call-1",
                stepIndex: 0,
                kind: "tool",
                name: "get_priority_queue",
                label: "Fetch Priority Queue",
                state: "running",
                input: {},
              },
              {
                type: "text",
                id: "t1",
                state: "streaming",
                text: "Checking CASE-0003...",
              },
            ],
          },
        ],
      }),
    );

    render(<AssistantWorkspace principalOverride={OP_ALICE} />);

    expect(screen.getByTestId("eve-status-indicator")).toHaveTextContent("Busy");
    expect(screen.getByTestId("eve-session-id")).toHaveTextContent("sess_abc123");
    expect(screen.getByTestId("eve-message-user")).toHaveTextContent("Operator (@ops_alice)");
    expect(screen.getByTestId("eve-message-assistant")).toHaveTextContent("2026-12-13 10:00:00 UTC");
    expect(screen.getByTestId("eve-tool-get_priority_queue")).toHaveTextContent("Running");

    // Token redacted from error display
    expect(screen.getByTestId("eve-error-banner")).toHaveTextContent("Bearer [REDACTED]");
    expect(screen.getByTestId("eve-error-banner")).not.toHaveTextContent("aaa.bbb.ccc");

    fireEvent.click(screen.getByRole("button", { name: "Cancel Active Request" }));
    await waitFor(() => expect(cancelSpy).toHaveBeenCalledTimes(1));
  });

  it("isolates persisted session cursor per tenant and user in sessionStorage and disables input while resuming", () => {
    window.sessionStorage.setItem(
      `qm_eve_session:${OP_ALICE.tenant_id}:${OP_ALICE.user_id}`,
      JSON.stringify({ sessionId: "sess_alice_only", streamIndex: 5 }),
    );

    useEveAgentMock.mockReturnValue(makeAgentReturn({ status: "resuming" }));

    const { unmount } = render(<AssistantWorkspace principalOverride={OP_ALICE} />);
    expect(useEveAgentMock.mock.calls[0]?.[0]?.initialSession).toEqual({
      sessionId: "sess_alice_only",
      streamIndex: 5,
    });
    expect(useEveAgentMock.mock.calls[0]?.[0]?.resume).toBe(true);
    expect(screen.getByLabelText("Assistant message")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    unmount();

    // Operator in Tenant B must never inherit Tenant A's session cursor
    useEveAgentMock.mockReset();
    useEveAgentMock.mockReturnValue(makeAgentReturn());
    render(<AssistantWorkspace principalOverride={OP_BOB_TENANT_B} />);
    expect(useEveAgentMock.mock.calls[0]?.[0]?.initialSession).toBeUndefined();
    expect(useEveAgentMock.mock.calls[0]?.[0]?.resume).toBe(false);
  });

  it("renders Eve HITL approval requests without auto-executing, calls respond(), and distinguishes PENDING backend approval from execution", async () => {
    const respondSpy = vi.fn(async () => ({}) as never);
    const viewWithInteraction = foldEvents(emptySessionView(), [
      {
        type: "interaction.opened",
        scope: { turnId: "turn-hitl" },
        data: {
          interactionId: "int-approval-1",
          subject: { callId: "call-approval-1" },
          request: {
            kind: "approval",
            prompt: "Approve creating a REFUND_EXECUTION approval request for case CASE-0001?",
            options: [
              { id: "approve", label: "Approve", style: "primary" },
              { id: "deny", label: "Deny", style: "danger" },
            ],
          },
        },
        meta: { at: "2026-12-13T10:05:00Z", position: { line: 0, index: 0 } },
      } as never,
    ]);

    useEveAgentMock.mockReturnValue(
      makeAgentReturn({
        view: viewWithInteraction,
        respond: respondSpy,
        messages: [
          {
            id: "m-hitl",
            role: "assistant",
            metadata: { turnId: "turn-hitl", status: "complete" },
            parts: [
              {
                type: "tool",
                callId: "call-approval-1",
                stepIndex: 0,
                kind: "tool",
                name: "request_action_approval",
                label: "Propose Approval Action",
                state: "approval",
                input: {
                  caseId: "CASE-0001",
                  actionType: "REFUND_EXECUTION",
                  proposedAction: { amount: 2499 },
                },
              },
              {
                type: "tool",
                callId: "call-completed-approval",
                stepIndex: 1,
                kind: "tool",
                name: "request_action_approval",
                label: "Propose Approval Action",
                state: "completed",
                input: { caseId: "CASE-0001", actionType: "REFUND_EXECUTION" },
                output: {
                  id: "appr-uuid-1",
                  case_id: "case-uuid-1",
                  action_type: "REFUND_EXECUTION",
                  status: "PENDING",
                  requested_by: "queuemind-operations-agent",
                  proposed_action: { amount: 2499 },
                },
              },
            ],
          },
        ],
      }),
    );

    render(<AssistantWorkspace principalOverride={OP_ALICE} />);

    // Did NOT auto-execute respond()
    expect(respondSpy).not.toHaveBeenCalled();

    const hitlPanel = screen.getByTestId("eve-hitl-panel");
    expect(hitlPanel).toHaveTextContent("REFUND_EXECUTION");
    expect(hitlPanel).toHaveTextContent("CASE-0001");
    expect(hitlPanel).toHaveTextContent("PENDING");

    // Persisted backend approval card clearly shows PENDING + workspace link
    expect(screen.getByTestId("backend-approval-created-appr-uuid-1")).toHaveTextContent(
      "Backend Approval Request Created: PENDING",
    );

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(respondSpy).toHaveBeenCalledWith([
        { interactionId: "int-approval-1", optionId: "approve" },
      ]),
    );
  });

  it("defers sessionStorage restoration until after React hydrateRoot without hydration mismatches", async () => {
    window.sessionStorage.setItem(
      `qm_eve_session:${OP_ALICE.tenant_id}:${OP_ALICE.user_id}`,
      JSON.stringify({ sessionId: "sess_ssr_safe_42", streamIndex: 3 }),
    );

    const observedOptions: Array<UseEveAgentOptions | undefined> = [];
    useEveAgentMock.mockImplementation((opts?: UseEveAgentOptions) => {
      observedOptions.push(opts);
      return makeAgentReturn({
        session: opts?.initialSession,
        status: opts?.resume ? "resuming" : "idle",
      });
    });

    const ssrHtml = renderToString(<AssistantWorkspace principalOverride={OP_ALICE} />);
    expect(ssrHtml).toContain("New session ready");
    expect(ssrHtml).not.toContain("sess_ssr_safe_42");
    expect(observedOptions[0]?.initialSession).toBeUndefined();
    expect(observedOptions[0]?.resume).toBe(false);

    const container = document.createElement("div");
    container.innerHTML = ssrHtml;
    document.body.appendChild(container);
    const hydrationErrors: unknown[] = [];
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation((...args) => {
      hydrationErrors.push(args);
    });

    try {
      let root: ReturnType<typeof hydrateRoot> | null = null;
      await act(async () => {
        root = hydrateRoot(container, <AssistantWorkspace principalOverride={OP_ALICE} />, {
          onRecoverableError: (err) => hydrationErrors.push(err),
        });
      });

      expect(hydrationErrors).toEqual([]);
      // First hydration pass matched SSR (initialSession undefined), then restored post-hydration
      expect(observedOptions.some((o) => o?.initialSession === undefined && o?.resume === false)).toBe(
        true,
      );
      expect(
        observedOptions.some(
          (o) => o?.initialSession?.sessionId === "sess_ssr_safe_42" && o?.resume === true,
        ),
      ).toBe(true);
      expect(container.querySelector('[data-testid="eve-session-id"]')).toHaveTextContent(
        "Session sess_ssr_safe_…",
      );

      await act(async () => {
        root?.unmount();
      });
    } finally {
      consoleErrorSpy.mockRestore();
      container.remove();
    }
  });
});
