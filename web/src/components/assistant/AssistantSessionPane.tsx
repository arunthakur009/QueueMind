"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useMemo, useState } from "react";
import {
  activeTurn,
  activity,
  APPROVE_OPTION_ID,
  DENY_OPTION_ID,
  openInteractions,
  type Interaction,
} from "eve/events";
import { type EveMessage, type EveToolPart, useEveAgent } from "eve/react";
import type { ClientSessionState } from "eve/client";
import { formatEnumLabel, formatTimestamp } from "@/lib/badges";
import {
  CSRF_HEADER_NAME,
  generateCorrelationId,
  readCsrfTokenFromDocument,
} from "@/lib/client-api";
import type { OperatorPrincipal } from "@/lib/types";

interface AssistantSessionPaneProps {
  principal: OperatorPrincipal;
  initialSession: ClientSessionState | null;
  onPersistSession: (next: ClientSessionState | null) => void;
  onResetSessionPane: () => void;
}

const STARTER_PROMPTS = [
  "Which case in the queue is most urgent right now and why?",
  "Summarize case history and latest request for Arun Prakash.",
  "What missing information exists on the highest-severity safety case?",
] as const;

function buildEveRequestHeaders(): Record<string, string> {
  const headers: Record<string, string> = {
    "X-Correlation-ID": generateCorrelationId(),
  };
  const csrf = readCsrfTokenFromDocument();
  if (csrf) {
    headers[CSRF_HEADER_NAME] = csrf;
  }
  return headers;
}

function redactPotentialToken(text: string): string {
  return text.replace(/Bearer\s+[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+/gi, "Bearer [REDACTED]");
}

function extractToolStateBadge(state: EveToolPart["state"]): string {
  switch (state) {
    case "approval":
      return "border-amber-300 bg-amber-100 text-amber-900";
    case "running":
    case "streaming":
    case "requested":
      return "border-blue-200 bg-blue-50 text-blue-800";
    case "completed":
      return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "failed":
    case "rejected":
    case "cancelled":
      return "border-red-200 bg-red-50 text-red-800";
    default:
      return "border-slate-200 bg-slate-100 text-slate-700";
  }
}

interface ParsedBackendApproval {
  id: string;
  caseId: string | null;
  actionType: string;
  status: string;
  requestedBy: string | null;
  proposedAction: Record<string, unknown> | null;
}

function parseCompletedApprovalOutput(part: EveToolPart): ParsedBackendApproval | null {
  if (part.name !== "request_action_approval" || part.state !== "completed" || !part.output) {
    return null;
  }
  const out = part.output as Record<string, unknown>;
  if (typeof out.id !== "string" || typeof out.status !== "string" || typeof out.action_type !== "string") {
    return null;
  }
  return {
    id: out.id,
    caseId: typeof out.case_id === "string" ? out.case_id : null,
    actionType: out.action_type,
    status: out.status,
    requestedBy: typeof out.requested_by === "string" ? out.requested_by : null,
    proposedAction:
      out.proposed_action && typeof out.proposed_action === "object" && !Array.isArray(out.proposed_action)
        ? (out.proposed_action as Record<string, unknown>)
        : null,
  };
}

function extractApprovalRequestMeta(interaction: Interaction, toolPart?: EveToolPart) {
  const input =
    (toolPart && "input" in toolPart && toolPart.input && typeof toolPart.input === "object"
      ? (toolPart.input as Record<string, unknown>)
      : interaction.call?.input && typeof interaction.call.input === "object"
        ? (interaction.call.input as Record<string, unknown>)
        : null) ?? null;

  return {
    caseId: typeof input?.caseId === "string" ? input.caseId : null,
    actionType: typeof input?.actionType === "string" ? input.actionType : null,
    proposedAction:
      input?.proposedAction && typeof input.proposedAction === "object" && !Array.isArray(input.proposedAction)
        ? (input.proposedAction as Record<string, unknown>)
        : null,
  };
}

export function AssistantSessionPane({
  principal,
  initialSession,
  onPersistSession,
  onResetSessionPane,
}: AssistantSessionPaneProps) {
  const [promptInput, setPromptInput] = useState("");
  const [lastSubmittedPrompt, setLastSubmittedPrompt] = useState<string | null>(null);
  const [clientTimestamps, setClientTimestamps] = useState<Record<string, string>>({});
  const [interactionInputs, setInteractionInputs] = useState<Record<string, string>>({});
  const [submittingInteractionId, setSubmittingInteractionId] = useState<string | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const handleSessionChange = useCallback(
    (nextSession: ClientSessionState | undefined) => {
      onPersistSession(nextSession ?? null);
    },
    [onPersistSession],
  );

  const agent = useEveAgent({
    baseUrl: "/api",
    headers: buildEveRequestHeaders,
    initialSession: initialSession ?? undefined,
    resume: initialSession !== null,
    onSessionChange: handleSessionChange,
  });

  const isResuming = agent.status === "resuming";
  const currentTurn = activeTurn(agent.view);
  const currentActivity = activity(agent.view);
  const pendingInteractions = openInteractions(agent.view).filter(
    (item) => item.request.kind !== "sign-in" && item.answer === undefined,
  );

  const turnTimestamps = useMemo(() => {
    const map = new Map<string, string>();
    for (const ev of agent.events) {
      const turnId = ev.scope?.turnId;
      if (turnId && ev.meta?.at && !map.has(turnId)) {
        map.set(turnId, ev.meta.at);
      }
    }
    return map;
  }, [agent.events]);

  const toolPartsByCallId = useMemo(() => {
    const map = new Map<string, EveToolPart>();
    for (const msg of agent.messages) {
      for (const part of msg.parts) {
        if (part.type === "tool") {
          map.set(part.callId, part);
        }
      }
    }
    return map;
  }, [agent.messages]);

  function resolveMessageTimestamp(msg: EveMessage): string | null {
    const turnId = msg.metadata?.turnId;
    if (turnId && turnTimestamps.has(turnId)) {
      return turnTimestamps.get(turnId) ?? null;
    }
    if (clientTimestamps[msg.id]) {
      return clientTimestamps[msg.id] ?? null;
    }
    const textPart = msg.parts.find((p) => p.type === "text");
    if (textPart && textPart.type === "text" && clientTimestamps[textPart.text]) {
      return clientTimestamps[textPart.text] ?? null;
    }
    return null;
  }

  async function submitPrompt(text: string) {
    const trimmed = text.trim();
    if (!trimmed || isResuming) {
      return;
    }
    setLocalError(null);
    setLastSubmittedPrompt(trimmed);
    setClientTimestamps((prev) => ({ ...prev, [trimmed]: new Date().toISOString() }));
    setPromptInput("");
    try {
      await agent.send(trimmed);
    } catch (err) {
      setLocalError(err instanceof Error ? redactPotentialToken(err.message) : "Failed to send message.");
    }
  }

  async function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await submitPrompt(promptInput);
  }

  async function handleCancel() {
    setLocalError(null);
    try {
      await agent.cancel();
    } catch (err) {
      setLocalError(err instanceof Error ? redactPotentialToken(err.message) : "Cancel failed.");
    }
  }

  async function handleAnswerInteraction(
    interactionId: string,
    answer: { optionId?: string; text?: string },
  ) {
    if (isResuming || submittingInteractionId) {
      return;
    }
    setLocalError(null);
    setSubmittingInteractionId(interactionId);
    try {
      await agent.respond([{ interactionId, ...answer }]);
    } catch (err) {
      setLocalError(
        err instanceof Error ? redactPotentialToken(err.message) : "Failed to submit HITL response.",
      );
    } finally {
      setSubmittingInteractionId(null);
    }
  }

  function handleNewConversation() {
    setLocalError(null);
    agent.newSession();
    onPersistSession(null);
    onResetSessionPane();
  }

  async function handleEndSession() {
    setLocalError(null);
    try {
      if (agent.session) {
        await agent.end();
      }
    } catch {
      // Clear local session cursor even if server session already ended
    } finally {
      agent.newSession();
      onPersistSession(null);
      onResetSessionPane();
    }
  }

  const combinedError = localError ?? (agent.error ? redactPotentialToken(agent.error.message) : null);

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">QueueMind Eve Assistant</h1>
          <p className="mt-1 text-sm text-slate-600">
            Authenticated Eve 1.11.0 operations assistant bound to{" "}
            <span className="font-mono font-medium text-slate-800">
              {principal.tenant_slug} / @{principal.username}
            </span>
            . Tool execution and approvals strictly follow FastAPI RBAC.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {agent.session ? (
            <span
              data-testid="eve-session-id"
              className="rounded border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-700"
            >
              Session {agent.session.sessionId.slice(0, 14)}…
            </span>
          ) : (
            <span className="rounded border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-500">
              New session ready
            </span>
          )}

          <button
            type="button"
            onClick={handleNewConversation}
            disabled={isResuming}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            New Conversation
          </button>

          {agent.session ? (
            <button
              type="button"
              onClick={() => void handleEndSession()}
              disabled={isResuming}
              className="rounded-md border border-red-200 bg-white px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50 disabled:opacity-50"
            >
              End Session
            </button>
          ) : null}
        </div>
      </div>

      {/* Connection & Activity Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-xs shadow-sm">
        <div className="flex items-center gap-2.5" data-testid="eve-status-indicator">
          <span
            className={`h-2.5 w-2.5 rounded-full ${
              agent.status === "idle"
                ? "bg-emerald-500"
                : agent.status === "resuming"
                  ? "bg-amber-500"
                  : "bg-blue-500 animate-pulse"
            }`}
          />
          <span className="font-semibold text-slate-800">
            Status: {formatEnumLabel(agent.status)}
          </span>
          {currentActivity.kind === "thinking" ? (
            <span className="text-blue-700">· Reasoning...</span>
          ) : currentActivity.kind === "calling" ? (
            <span className="font-mono text-blue-700">
              · Calling {currentActivity.names.join(", ")}
            </span>
          ) : currentActivity.kind === "waiting-on-interaction" ? (
            <span className="font-medium text-amber-800">· Waiting on human approval/input</span>
          ) : null}
        </div>

        {currentTurn !== undefined ? (
          <button
            type="button"
            onClick={() => void handleCancel()}
            className="rounded border border-red-300 bg-red-50 px-2.5 py-1 font-medium text-red-800 hover:bg-red-100"
          >
            Cancel Active Request
          </button>
        ) : null}
      </div>

      {combinedError ? (
        <div
          role="alert"
          data-testid="eve-error-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-xs text-red-900"
        >
          <span>{combinedError}</span>
          <div className="flex gap-2">
            {agent.session ? (
              <button
                type="button"
                onClick={() => void agent.resume().catch(() => {})}
                className="rounded border border-red-300 bg-white px-2.5 py-1 font-medium text-red-800 hover:bg-red-100"
              >
                Reconnect Stream
              </button>
            ) : null}
            {lastSubmittedPrompt ? (
              <button
                type="button"
                onClick={() => void submitPrompt(lastSubmittedPrompt)}
                className="rounded border border-red-300 bg-white px-2.5 py-1 font-medium text-red-800 hover:bg-red-100"
              >
                Retry Last Prompt
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* HITL Open Interactions Panel */}
      {pendingInteractions.length > 0 ? (
        <section
          aria-label="Pending human-in-the-loop approvals"
          data-testid="eve-hitl-panel"
          className="space-y-3 rounded-lg border-2 border-amber-400 bg-amber-50 p-4 shadow-sm"
        >
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-amber-950">
              Human-in-the-Loop Action Confirmation ({pendingInteractions.length})
            </h2>
            <span className="rounded bg-amber-200 px-2 py-0.5 text-[11px] font-semibold text-amber-950">
              Approval Boundary
            </span>
          </div>

          {pendingInteractions.map((item) => {
            const subjectCallId = item.call?.callId;
            const matchingTool = subjectCallId ? toolPartsByCallId.get(subjectCallId) : undefined;
            const meta = extractApprovalRequestMeta(item, matchingTool);
            const isBusy = submittingInteractionId === item.interactionId;

            return (
              <div
                key={item.interactionId}
                data-testid={`hitl-request-${item.interactionId}`}
                className="space-y-3 rounded-md border border-amber-300 bg-white p-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-slate-900">
                    {item.request.title ??
                      (item.request.kind === "approval"
                        ? "Approval Required to Submit Action Request"
                        : "Operator Input Required")}
                  </span>
                  {meta.caseId ? (
                    <Link
                      href={`/cases/${encodeURIComponent(meta.caseId)}`}
                      className="font-mono text-amber-800 underline hover:text-amber-950"
                    >
                      Case: {meta.caseId}
                    </Link>
                  ) : null}
                </div>

                <p className="text-sm text-slate-800">{item.request.prompt}</p>

                {meta.actionType || meta.proposedAction ? (
                  <div className="rounded border border-slate-200 bg-slate-50 p-2.5">
                    {meta.actionType ? (
                      <p className="font-mono font-semibold text-slate-900">
                        Proposed Action: {meta.actionType}
                      </p>
                    ) : null}
                    {meta.proposedAction ? (
                      <pre className="mt-1 overflow-x-auto font-mono text-[11px] text-slate-700">
                        {JSON.stringify(meta.proposedAction, null, 2)}
                      </pre>
                    ) : null}
                  </div>
                ) : null}

                <p className="text-[11px] text-amber-900">
                  Confirming here only authorizes creating a <strong>PENDING</strong> approval
                  record in FastAPI. Managers must separately approve and execute it in Case
                  Workspace.
                </p>

                <div className="flex flex-wrap items-center gap-2">
                  {(item.request.options && item.request.options.length > 0
                    ? item.request.options
                    : [
                        { id: APPROVE_OPTION_ID, label: "Approve Request Creation", style: "primary" as const },
                        { id: DENY_OPTION_ID, label: "Reject Request", style: "danger" as const },
                      ]
                  ).map((option) => (
                    <button
                      key={option.id}
                      type="button"
                      disabled={isResuming || isBusy}
                      onClick={() =>
                        void handleAnswerInteraction(item.interactionId, { optionId: option.id })
                      }
                      className={`rounded px-3 py-1.5 font-medium text-white disabled:opacity-50 ${
                        option.style === "danger" || option.id === DENY_OPTION_ID
                          ? "bg-red-700 hover:bg-red-800"
                          : "bg-emerald-700 hover:bg-emerald-800"
                      }`}
                    >
                      {option.label}
                    </button>
                  ))}

                  {item.request.allowFreeform ? (
                    <div className="flex flex-1 items-center gap-2">
                      <input
                        type="text"
                        placeholder="Optional response note..."
                        value={interactionInputs[item.interactionId] ?? ""}
                        onChange={(e) =>
                          setInteractionInputs((prev) => ({
                            ...prev,
                            [item.interactionId]: e.target.value,
                          }))
                        }
                        className="flex-1 rounded border border-slate-300 px-2.5 py-1 text-xs"
                      />
                      <button
                        type="button"
                        disabled={isResuming || isBusy || !(interactionInputs[item.interactionId] ?? "").trim()}
                        onClick={() =>
                          void handleAnswerInteraction(item.interactionId, {
                            text: (interactionInputs[item.interactionId] ?? "").trim(),
                          })
                        }
                        className="rounded border border-slate-300 bg-slate-900 px-3 py-1.5 font-medium text-white disabled:opacity-50"
                      >
                        Submit Answer
                      </button>
                    </div>
                  ) : null}
                </div>
              </div>
            );
          })}
        </section>
      ) : null}

      {/* Conversation Transcript */}
      <section
        aria-label="Assistant conversation"
        className="flex min-h-[380px] flex-col rounded-lg border border-slate-200 bg-white shadow-sm"
      >
        <div className="flex-1 space-y-4 overflow-y-auto p-5" data-testid="eve-message-list">
          {agent.messages.length === 0 ? (
            <div className="space-y-4 py-8 text-center">
              <p className="text-sm font-medium text-slate-800">
                Ask QueueMind Eve Assistant to inspect priorities, investigate consolidated cases,
                or explain deterministic risk signals.
              </p>
              <div className="mx-auto flex max-w-2xl flex-wrap justify-center gap-2">
                {STARTER_PROMPTS.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    disabled={isResuming}
                    onClick={() => void submitPrompt(sample)}
                    className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                  >
                    {sample}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            agent.messages.map((msg) => {
              const isUser = msg.role === "user";
              const msgTimestamp = resolveMessageTimestamp(msg);

              return (
                <article
                  key={msg.id}
                  data-testid={`eve-message-${msg.role}`}
                  className={`rounded-lg border p-4 ${
                    isUser
                      ? "ml-auto max-w-3xl border-slate-200 bg-slate-900 text-white"
                      : "mr-auto max-w-4xl border-slate-200 bg-slate-50 text-slate-900"
                  }`}
                >
                  <header className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2">
                      <span
                        className={`rounded px-2 py-0.5 font-semibold ${
                          isUser
                            ? "bg-slate-700 text-slate-100"
                            : "bg-amber-100 text-amber-900"
                        }`}
                      >
                        {isUser ? `Operator (@${principal.username})` : "QueueMind Eve Agent"}
                      </span>
                      {msg.metadata?.status === "streaming" ? (
                        <span className="text-blue-700">Streaming...</span>
                      ) : msg.metadata?.status === "failed" ? (
                        <span className="text-red-600">Failed</span>
                      ) : null}
                    </div>
                    <span className={isUser ? "text-slate-300" : "text-slate-500"}>
                      {msgTimestamp ? formatTimestamp(msgTimestamp) : "Live turn"}
                    </span>
                  </header>

                  <div className="space-y-3">
                    {msg.parts.map((part, idx) => {
                      if (part.type === "text") {
                        return (
                          <p
                            key={part.id ?? `text-${idx}`}
                            className="whitespace-pre-wrap break-words text-sm"
                          >
                            {redactPotentialToken(part.text)}
                          </p>
                        );
                      }

                      if (part.type === "reasoning") {
                        return (
                          <details
                            key={part.id ?? `reason-${idx}`}
                            className="rounded border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600"
                          >
                            <summary className="cursor-pointer font-medium text-slate-700">
                              Reasoning {part.state === "streaming" ? "(streaming...)" : "trace"}
                            </summary>
                            <p className="mt-2 whitespace-pre-wrap">{part.text}</p>
                          </details>
                        );
                      }

                      if (part.type === "tool") {
                        if (part.hidden) {
                          return null;
                        }
                        const backendApproval = parseCompletedApprovalOutput(part);
                        return (
                          <div
                            key={part.callId}
                            data-testid={`eve-tool-${part.name}`}
                            className="rounded border border-slate-200 bg-white p-3 text-xs text-slate-800"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex items-center gap-2">
                                <span className="font-mono font-semibold text-slate-900">
                                  {part.label || part.name}
                                </span>
                                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                                  {part.kind}
                                </span>
                              </div>
                              <span
                                className={`rounded border px-2 py-0.5 text-[11px] font-medium ${extractToolStateBadge(part.state)}`}
                              >
                                {formatEnumLabel(part.state)}
                              </span>
                            </div>

                            {part.error ? (
                              <p className="mt-2 text-red-700">
                                {redactPotentialToken(part.error.message)}
                              </p>
                            ) : null}

                            {backendApproval ? (
                              <div
                                data-testid={`backend-approval-created-${backendApproval.id}`}
                                className="mt-2 rounded border border-amber-200 bg-amber-50 p-2.5 text-amber-950"
                              >
                                <p className="font-semibold">
                                  Backend Approval Request Created: {backendApproval.status}
                                </p>
                                <p className="mt-1 font-mono text-[11px]">
                                  ID: {backendApproval.id} · Action: {backendApproval.actionType}
                                </p>
                                {backendApproval.proposedAction ? (
                                  <pre className="mt-1 overflow-x-auto rounded bg-white p-1.5 font-mono text-[11px]">
                                    {JSON.stringify(backendApproval.proposedAction, null, 2)}
                                  </pre>
                                ) : null}
                                {backendApproval.caseId ? (
                                  <Link
                                    href={`/cases/${encodeURIComponent(backendApproval.caseId)}`}
                                    className="mt-1.5 inline-block font-medium text-amber-900 underline"
                                  >
                                    Open Case Workspace to Review / Execute →
                                  </Link>
                                ) : null}
                              </div>
                            ) : null}
                          </div>
                        );
                      }

                      if (part.type === "file") {
                        return (
                          <div
                            key={`file-${idx}`}
                            className="rounded border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700"
                          >
                            Attachment: {part.filename ?? "file"} ({part.mediaType})
                          </div>
                        );
                      }

                      if (part.type === "interaction") {
                        return (
                          <div
                            key={part.interactionId}
                            className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
                          >
                            Interaction ({part.request.kind}): {part.request.prompt} · Status:{" "}
                            <strong>{part.status}</strong>
                            {part.outcome ? ` (${part.outcome})` : ""}
                          </div>
                        );
                      }

                      return null;
                    })}
                  </div>
                </article>
              );
            })
          )}
        </div>

        <form
          onSubmit={handleFormSubmit}
          className="border-t border-slate-200 bg-slate-50 p-4"
          aria-label="Send message to Eve Assistant"
        >
          <div className="flex gap-2">
            <input
              type="text"
              aria-label="Assistant message"
              value={promptInput}
              onChange={(e) => setPromptInput(e.target.value)}
              disabled={isResuming}
              placeholder={
                isResuming
                  ? "Resuming previous conversation..."
                  : "Ask Eve about urgent cases, risk signals, history, or propose an approval..."
              }
              className="flex-1 rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100"
            />
            <button
              type="submit"
              disabled={isResuming || !promptInput.trim()}
              className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              Send
            </button>
          </div>
          <p className="mt-2 text-[11px] text-slate-500">
            Assistant replies are advisory only. Consequential actions require FastAPI approval and
            explicit operator execution.
          </p>
        </form>
      </section>
    </div>
  );
}
