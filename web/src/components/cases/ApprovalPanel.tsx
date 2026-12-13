"use client";

import { useState } from "react";
import {
  canOperateApprovals,
  formatEnumLabel,
  formatTimestamp,
  getApprovalStatusBadgeClass,
} from "@/lib/badges";
import { BackendApiError, decideApproval, executeApproval } from "@/lib/client-api";
import type {
  ApprovalRead,
  ExternalActionExecutionRead,
  UserRole,
} from "@/lib/types";

interface ApprovalPanelProps {
  approvals: readonly ApprovalRead[];
  executions: readonly ExternalActionExecutionRead[];
  executionsError: string | null;
  operatorUsername: string;
  operatorRole: UserRole;
  onUpdated: () => Promise<void>;
}

function makeIdempotencyKey(approvalId: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `ui-${approvalId.slice(0, 8)}-${crypto.randomUUID()}`;
  }
  return `ui-${approvalId.slice(0, 8)}-${Date.now()}`;
}

export function ApprovalPanel({
  approvals,
  executions,
  executionsError,
  operatorUsername,
  operatorRole,
  onUpdated,
}: ApprovalPanelProps) {
  const [commentsById, setCommentsById] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const canDecide = canOperateApprovals(operatorRole);
  const executionByApproval = new Map<string, ExternalActionExecutionRead>();
  for (const ex of executions) {
    executionByApproval.set(ex.approval_id, ex);
  }

  async function handleDecision(approvalId: string, decision: "APPROVED" | "REJECTED") {
    if (busyId) {
      return;
    }
    setBusyId(approvalId);
    setError(null);
    setFeedback(null);

    try {
      const comment = commentsById[approvalId]?.trim();
      await decideApproval(approvalId, {
        decision,
        ...(comment ? { reviewer_comment: comment } : {}),
      });
      setFeedback(`Approval marked ${decision}.`);
      await onUpdated();
    } catch (err) {
      if (err instanceof BackendApiError) {
        if (err.status === 410) {
          setError(`Approval expired (410): ${err.detail}`);
          await onUpdated();
        } else {
          setError(`${err.detail} (HTTP ${err.status})`);
        }
      } else {
        setError(err instanceof Error ? err.message : "Failed to record decision.");
      }
    } finally {
      setBusyId(null);
    }
  }

  async function handleExecute(approvalId: string) {
    if (busyId) {
      return;
    }
    setBusyId(approvalId);
    setError(null);
    setFeedback(null);

    try {
      const outcome = await executeApproval(approvalId, makeIdempotencyKey(approvalId));
      setFeedback(
        `Adapter execution ${outcome.status} via ${outcome.adapter_name}.`,
      );
      await onUpdated();
    } catch (err) {
      if (err instanceof BackendApiError) {
        setError(`${err.detail} (HTTP ${err.status})`);
      } else {
        setError(err instanceof Error ? err.message : "Failed to execute approved action.");
      }
    } finally {
      setBusyId(null);
    }
  }

  const pendingCount = approvals.filter((a) => a.status === "PENDING").length;

  return (
    <section
      aria-label="Approvals and human-in-the-loop controls"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
            Approvals & Action Governance
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Consequential actions require explicit decision and separate idempotent execution.
          </p>
        </div>
        {pendingCount > 0 ? (
          <span className="rounded-full border border-amber-300 bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900">
            {pendingCount} Pending Decision
          </span>
        ) : null}
      </div>

      {executionsError ? (
        <div className="mt-3 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          Execution history unavailable: {executionsError}
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          data-testid="approval-error"
          className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
        >
          {error}
        </div>
      ) : null}

      {feedback ? (
        <div
          role="status"
          data-testid="approval-feedback"
          className="mt-3 rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
        >
          {feedback}
        </div>
      ) : null}

      {approvals.length === 0 ? (
        <p className="mt-4 text-sm italic text-slate-500">
          No approval requests have been submitted for this case.
        </p>
      ) : (
        <ul className="mt-4 space-y-3" data-testid="approval-list">
          {approvals.map((approval) => {
            const execution = executionByApproval.get(approval.id);
            const isSelfRequest = operatorUsername === approval.requested_by;
            const isPending = approval.status === "PENDING";
            const isApprovedReady = approval.status === "APPROVED" && !execution;

            return (
              <li
                key={approval.id}
                data-testid={`approval-item-${approval.id}`}
                className="rounded-md border border-slate-200 bg-slate-50/70 p-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-semibold text-slate-900">
                      {approval.action_type}
                    </span>
                    <span
                      className={`rounded px-2 py-0.5 text-[11px] font-semibold ${getApprovalStatusBadgeClass(approval.status)}`}
                    >
                      {approval.status}
                    </span>
                  </div>
                  <span className="text-slate-500">
                    Created {formatTimestamp(approval.created_at)}
                  </span>
                </div>

                <div className="mt-2 grid grid-cols-1 gap-1 text-slate-700 sm:grid-cols-2">
                  <span>
                    Requested by: <strong className="font-mono">{approval.requested_by}</strong>
                  </span>
                  <span>
                    Reviewed by:{" "}
                    {approval.reviewed_by ? (
                      <strong className="font-mono">@{approval.reviewed_by}</strong>
                    ) : (
                      <span className="italic text-slate-400">Pending</span>
                    )}
                  </span>
                </div>

                <pre className="mt-2 overflow-x-auto rounded border border-slate-200 bg-white p-2 font-mono text-[11px] text-slate-700">
                  {JSON.stringify(approval.proposed_action, null, 2)}
                </pre>

                {approval.reviewer_comment ? (
                  <p className="mt-2 text-slate-700">
                    <strong>Reviewer comment:</strong> {approval.reviewer_comment}
                  </p>
                ) : null}

                {execution ? (
                  <div className="mt-3 rounded border border-slate-200 bg-white p-2.5">
                    <p className="font-semibold text-slate-800">
                      Execution Record ({formatEnumLabel(execution.status)})
                    </p>
                    <p className="mt-1 text-slate-600">
                      Adapter: <span className="font-mono">{execution.adapter_name}</span> ·
                      Initiated by: <span className="font-mono">@{execution.initiated_by}</span>
                    </p>
                    {execution.error_message ? (
                      <p className="mt-1 text-red-700">{execution.error_message}</p>
                    ) : null}
                  </div>
                ) : null}

                {isPending ? (
                  <div className="mt-3 border-t border-slate-200 pt-3">
                    {!canDecide ? (
                      <p className="italic text-slate-500">
                        Manager, Ops Lead, or Admin role required to approve or reject actions.
                      </p>
                    ) : isSelfRequest ? (
                      <p className="italic text-amber-800">
                        Self-approval is blocked by governance policy: another manager must decide.
                      </p>
                    ) : (
                      <div className="space-y-2">
                        <input
                          type="text"
                          aria-label={`Reviewer comment for ${approval.action_type}`}
                          placeholder="Optional decision comment..."
                          value={commentsById[approval.id] ?? ""}
                          onChange={(e) =>
                            setCommentsById((prev) => ({
                              ...prev,
                              [approval.id]: e.target.value,
                            }))
                          }
                          disabled={busyId === approval.id}
                          className="block w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        />
                        <div className="flex gap-2">
                          <button
                            type="button"
                            disabled={busyId === approval.id}
                            onClick={() => void handleDecision(approval.id, "APPROVED")}
                            className="rounded bg-emerald-700 px-3 py-1.5 font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
                          >
                            Approve
                          </button>
                          <button
                            type="button"
                            disabled={busyId === approval.id}
                            onClick={() => void handleDecision(approval.id, "REJECTED")}
                            className="rounded bg-red-700 px-3 py-1.5 font-medium text-white hover:bg-red-800 disabled:opacity-50"
                          >
                            Reject
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                ) : null}

                {isApprovedReady && canDecide ? (
                  <div className="mt-3 border-t border-slate-200 pt-3">
                    <button
                      type="button"
                      disabled={busyId === approval.id}
                      onClick={() => void handleExecute(approval.id)}
                      className="rounded bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                    >
                      {busyId === approval.id ? "Executing..." : "Execute Approved Action (Sandbox)"}
                    </button>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
