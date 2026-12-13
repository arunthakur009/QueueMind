import { act } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { fireEvent, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AssistantWorkspace } from "@/components/assistant/AssistantWorkspace";
import type { OperatorPrincipal } from "@/lib/types";

const OP_ALICE: OperatorPrincipal = {
  user_id: "aaaaaaaa-0000-4000-8000-000000000001",
  tenant_id: "tttttttt-0000-4000-8000-000000000001",
  tenant_slug: "acme",
  username: "ops_alice",
  display_name: "Alice Ops",
  role: "ops_lead",
};

function makeNdjsonStreamResponse(lines: unknown[], tailIndex: number): Response {
  const encoder = new TextEncoder();
  const payload = lines.map((line) => JSON.stringify(line)).join("\n") + "\n";
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
  return new Response(body, {
    status: 200,
    headers: {
      "Content-Type": "application/x-ndjson; charset=utf-8",
      "x-eve-stream-version": "27",
      "x-eve-stream-tail-index": String(tailIndex),
      "x-eve-stream-format": "ndjson",
    },
  });
}

describe("AssistantWorkspace real useEveAgent SSR + hydrateRoot regression", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    document.cookie = "qm_csrf=csrf-hydration-check; path=/";
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("matches SSR HTML on first hydration, restores persisted Eve session, and streams prompt without duplicating sessions", async () => {
    const savedSessionId = "wrun_restored_987654";
    window.sessionStorage.setItem(
      `qm_eve_session:${OP_ALICE.tenant_id}:${OP_ALICE.user_id}`,
      JSON.stringify({ sessionId: savedSessionId, streamIndex: 0 }),
    );

    const streamCalls: string[] = [];
    const sessionCreateCalls: string[] = [];
    const sessionTurnCalls: Array<{ url: string; body: string }> = [];
    const encoder = new TextEncoder();
    let streamController: ReadableStreamDefaultController<Uint8Array> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? "GET").toUpperCase();

      if (url === "/api/eve/v1/session" && method === "POST") {
        sessionCreateCalls.push(url);
        return new Response(JSON.stringify({ ok: true, sessionId: "wrun_duplicate_should_not_happen" }), {
          status: 202,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.startsWith(`/api/eve/v1/session/${savedSessionId}/stream`) && method === "GET") {
        streamCalls.push(url);
        const body = new ReadableStream<Uint8Array>({
          start(controller) {
            streamController = controller;
            controller.enqueue(
              encoder.encode(
                JSON.stringify({
                  at: "2026-12-13T14:00:00.000Z",
                  facts: [
                    {
                      type: "session.started",
                      data: { runtime: { agentId: "agent", agentName: "agent", eveVersion: "1.11.0" } },
                    },
                  ],
                }) + "\n",
              ),
            );
          },
        });
        return new Response(body, {
          status: 200,
          headers: {
            "Content-Type": "application/x-ndjson; charset=utf-8",
            "x-eve-stream-version": "27",
            "x-eve-stream-tail-index": "0",
            "x-eve-stream-format": "ndjson",
          },
        });
      }

      if (url === `/api/eve/v1/session/${savedSessionId}` && method === "POST") {
        sessionTurnCalls.push({ url, body: String(init?.body ?? "") });
        streamController?.enqueue(
          encoder.encode(
            JSON.stringify({
              at: "2026-12-13T14:00:01.000Z",
              facts: [
                {
                  type: "turn.started",
                  scope: { turnId: "turn_1" },
                  data: { cause: { deliveryId: "del_follow_1" }, follows: null, turnId: "turn_1" },
                },
                {
                  type: "delivery.consumed",
                  scope: { turnId: "turn_1" },
                  data: {
                    deliveryId: "del_follow_1",
                    parts: [{ kind: "text", text: "Check CASE-0003 status" }],
                    turnId: "turn_1",
                  },
                },
                {
                  type: "model.requested",
                  scope: { runId: "run_1", turnId: "turn_1" },
                  data: { owner: { turnId: "turn_1" }, runId: "run_1" },
                },
                {
                  type: "model.started",
                  scope: { runId: "run_1", turnId: "turn_1" },
                  data: { attempt: 0, modelId: "mock", runId: "run_1" },
                },
                {
                  type: "content.completed",
                  scope: { runId: "run_1", turnId: "turn_1" },
                  data: {
                    kind: "text",
                    partId: "run_1.0",
                    phase: "reply",
                    runId: "run_1",
                    value: "CASE-0003 remains P0_CRITICAL.",
                  },
                },
                {
                  type: "model.settled",
                  scope: { runId: "run_1", turnId: "turn_1" },
                  data: { finishReason: "stop", outcome: "completed", runId: "run_1" },
                },
                {
                  type: "turn.settled",
                  scope: { turnId: "turn_1" },
                  data: { outcome: "completed", reply: ["run_1.0"], turnId: "turn_1" },
                },
                {
                  type: "delivery.settled",
                  scope: { turnId: "turn_1" },
                  data: { deliveryId: "del_follow_1", outcome: "handled", turnId: "turn_1" },
                },
              ],
            }) + "\n",
          ),
        );
        return new Response(
          JSON.stringify({ ok: true, sessionId: savedSessionId, deliveryId: "del_follow_1" }),
          { status: 202, headers: { "Content-Type": "application/json" } },
        );
      }

      throw new Error(`Unexpected fetch in test: ${method} ${url}`);
    });

    const ssrHtml = renderToString(<AssistantWorkspace principalOverride={OP_ALICE} />);
    expect(ssrHtml).toContain("New session ready");
    expect(ssrHtml).not.toContain("eve-session-id");

    const container = document.createElement("div");
    container.innerHTML = ssrHtml;
    document.body.appendChild(container);

    const recoverableErrors: unknown[] = [];
    const consoleErrors: unknown[] = [];
    const consoleErrSpy = vi.spyOn(console, "error").mockImplementation((...args) => {
      consoleErrors.push(args);
    });

    let root: ReturnType<typeof hydrateRoot> | null = null;
    try {
      await act(async () => {
        root = hydrateRoot(container, <AssistantWorkspace principalOverride={OP_ALICE} />, {
          onRecoverableError: (err) => recoverableErrors.push(err),
        });
      });

      await waitFor(() => {
        const badge = container.querySelector('[data-testid="eve-session-id"]');
        expect(badge).not.toBeNull();
        expect(badge?.textContent).toContain("Session wrun_restored_");
      });

      expect(recoverableErrors).toEqual([]);
      expect(consoleErrors).toEqual([]);
      expect(sessionCreateCalls).toEqual([]);
      await waitFor(() => {
        expect(streamCalls.length).toBeGreaterThanOrEqual(1);
      });

      const input = container.querySelector('input[aria-label="Assistant message"]') as HTMLInputElement;
      const sendBtn = container.querySelector('button[type="submit"]') as HTMLButtonElement;
      await waitFor(() => {
        expect(input.disabled).toBe(false);
      });

      fireEvent.change(input, { target: { value: "Check CASE-0003 status" } });
      await act(async () => {
        fireEvent.click(sendBtn);
      });

      await waitFor(() => {
        expect(sessionTurnCalls).toHaveLength(1);
        expect(container.textContent).toContain("CASE-0003 remains P0_CRITICAL.");
      });
      expect(sessionCreateCalls).toEqual([]);
    } finally {
      if (root) {
        await act(async () => {
          root?.unmount();
        });
      }
      consoleErrSpy.mockRestore();
      container.remove();
    }
  });

  it("hydrates cleanly with a fresh session when sessionStorage is empty and submits once", async () => {
    const fetchCalls: Array<{ method: string; url: string }> = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      fetchCalls.push({ method, url });

      if (url === "/api/eve/v1/session" && method === "POST") {
        return new Response(
          JSON.stringify({ ok: true, sessionId: "wrun_fresh_001", deliveryId: "del_fresh_1" }),
          { status: 202, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.startsWith("/api/eve/v1/session/wrun_fresh_001/stream") && method === "GET") {
        return makeNdjsonStreamResponse(
          [
            {
              at: "2026-12-13T14:01:00.000Z",
              facts: [
                {
                  type: "turn.started",
                  scope: { turnId: "turn_0" },
                  data: { cause: { deliveryId: "del_fresh_1" }, follows: null, turnId: "turn_0" },
                },
                {
                  type: "delivery.consumed",
                  scope: { turnId: "turn_0" },
                  data: {
                    deliveryId: "del_fresh_1",
                    parts: [{ kind: "text", text: "Summarize queue" }],
                    turnId: "turn_0",
                  },
                },
                {
                  type: "model.requested",
                  scope: { runId: "run_0", turnId: "turn_0" },
                  data: { owner: { turnId: "turn_0" }, runId: "run_0" },
                },
                {
                  type: "model.started",
                  scope: { runId: "run_0", turnId: "turn_0" },
                  data: { attempt: 0, modelId: "mock", runId: "run_0" },
                },
                {
                  type: "content.completed",
                  scope: { runId: "run_0", turnId: "turn_0" },
                  data: {
                    kind: "text",
                    partId: "run_0.0",
                    phase: "reply",
                    runId: "run_0",
                    value: "Queue has 7 cases with 1 P0_CRITICAL.",
                  },
                },
                {
                  type: "model.settled",
                  scope: { runId: "run_0", turnId: "turn_0" },
                  data: { finishReason: "stop", outcome: "completed", runId: "run_0" },
                },
                {
                  type: "turn.settled",
                  scope: { turnId: "turn_0" },
                  data: { outcome: "completed", reply: ["run_0.0"], turnId: "turn_0" },
                },
              ],
            },
            { $eve: "stream.ended" },
          ],
          1,
        );
      }

      throw new Error(`Unexpected fetch in fresh test: ${method} ${url}`);
    });

    const ssrHtml = renderToString(<AssistantWorkspace principalOverride={OP_ALICE} />);
    expect(ssrHtml).toContain("New session ready");

    const container = document.createElement("div");
    container.innerHTML = ssrHtml;
    document.body.appendChild(container);

    const recoverableErrors: unknown[] = [];
    const consoleErrors: unknown[] = [];
    const consoleErrSpy = vi.spyOn(console, "error").mockImplementation((...args) => {
      consoleErrors.push(args);
    });

    let root: ReturnType<typeof hydrateRoot> | null = null;
    try {
      await act(async () => {
        root = hydrateRoot(container, <AssistantWorkspace principalOverride={OP_ALICE} />, {
          onRecoverableError: (err) => recoverableErrors.push(err),
        });
      });

      expect(recoverableErrors).toEqual([]);
      expect(consoleErrors).toEqual([]);
      expect(container.textContent).toContain("New session ready");
      expect(fetchCalls).toEqual([]);

      const input = container.querySelector('input[aria-label="Assistant message"]') as HTMLInputElement;
      const sendBtn = container.querySelector('button[type="submit"]') as HTMLButtonElement;
      fireEvent.change(input, { target: { value: "Summarize queue" } });
      await act(async () => {
        fireEvent.click(sendBtn);
      });

      await waitFor(() => {
        expect(container.textContent).toContain("Queue has 7 cases with 1 P0_CRITICAL.");
      });
      expect(fetchCalls.filter((c) => c.url === "/api/eve/v1/session")).toHaveLength(1);
    } finally {
      if (root) {
        await act(async () => {
          root?.unmount();
        });
      }
      consoleErrSpy.mockRestore();
      container.remove();
    }
  });
});
