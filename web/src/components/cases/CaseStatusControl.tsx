"use client";

import { type FormEvent, useState } from "react";
import { canOperateApprovals, formatEnumLabel } from "@/lib/badges";
import { BackendApiError, updateCaseStatus } from "@/lib/client-api";
import type { CaseRead, CaseStatus, UserRole } from "@/lib/types";

interface CaseStatusControlProps {
  caseData: CaseRead;
  operatorRole: UserRole;
  onStatusUpdated: () => Promise<void>;
}

/**
 * Mirrors FastAPI's documented ALLOWED_CASE_STATUS_TRANSITIONS strictly as UI affordance;
 * FastAPI enforces transitions, expected_status, and high-severity RBAC server-side.
 */
const BACKEND_WORKFLOW_TARGETS: Record<CaseStatus, readonly CaseStatus[]> = {
  NEW: [
    "TRIAGED",
    "ASSIGNED",
    "IN_PROGRESS",
    "AWAITING_CUSTOMER",
    "AWAITING_APPROVAL",
    "ESCALATED",
    "RESOLVED",
    "CLOSED",
  ],
  TRIAGED: [
    "ASSIGNED",
    "IN_PROGRESS",
    "AWAITING_CUSTOMER",
    "AWAITING_APPROVAL",
    "ESCALATED",
    "RESOLVED",
    "CLOSED",
  ],
  ASSIGNED: [
    "TRIAGED",
    "IN_PROGRESS",
    "AWAITING_CUSTOMER",
    "AWAITING_APPROVAL",
    "ESCALATED",
    "RESOLVED",
    "CLOSED",
  ],
  IN_PROGRESS: [
    "TRIAGED",
    "ASSIGNED",
    "AWAITING_CUSTOMER",
    "AWAITING_APPROVAL",
    "ESCALATED",
    "RESOLVED",
    "CLOSED",
  ],
  AWAITING_CUSTOMER: [
    "TRIAGED",
    "ASSIGNED",
    "IN_PROGRESS",
    "AWAITING_APPROVAL",
    "ESCALATED",
    "RESOLVED",
    "CLOSED",
  ],
  AWAITING_APPROVAL: [
    "TRIAGED",
    "ASSIGNED",
    "IN_PROGRESS",
    "AWAITING_CUSTOMER",
    "ESCALATED",
    "RESOLVED",
    "CLOSED",
  ],
  ESCALATED: [
    "IN_PROGRESS",
    "AWAITING_CUSTOMER",
    "AWAITING_APPROVAL",
    "RESOLVED",
    "CLOSED",
  ],
  RESOLVED: ["CLOSED"],
  CLOSED: [],
};

export function CaseStatusControl({
  caseData,
  operatorRole,
  onStatusUpdated,
}: CaseStatusControlProps) {
  const allowedTargets = BACKEND_WORKFLOW_TARGETS[caseData.status] ?? [];
  const [targetStatus, setTargetStatus] = useState<CaseStatus | "">(allowedTargets[0] ?? "");
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflictStale, setConflictStale] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const isHighSeverityOrEscalated =
    caseData.priority === "P0_CRITICAL" ||
    caseData.priority === "P1_HIGH" ||
    caseData.status === "ESCALATED";
  const isClosingTarget = targetStatus === "RESOLVED" || targetStatus === "CLOSED";
  const requiresReason = isHighSeverityOrEscalated && isClosingTarget;
  const blockedHighSeverityClose = requiresReason && !canOperateApprovals(operatorRole);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || !targetStatus) {
      return;
    }

    setError(null);
    setConflictStale(false);
    setFeedback(null);

    if (requiresReason && !reason.trim()) {
      setError("A non-empty reason is required to resolve or close P0, P1, or escalated cases.");
      return;
    }

    setSubmitting(true);
    try {
      await updateCaseStatus(caseData.case_reference, {
        status: targetStatus,
        expected_status: caseData.status,
        ...(reason.trim() ? { reason: reason.trim() } : {}),
      });
      setReason("");
      setFeedback(`Status updated to ${formatEnumLabel(targetStatus)}. Priority preserved.`);
      await onStatusUpdated();
    } catch (err) {
      if (err instanceof BackendApiError) {
        if (err.status === 409) {
          setConflictStale(true);
          setError(
            `Conflict (409): ${err.detail} Another operator may have updated this case—reload before retrying.`,
          );
        } else if (err.status === 403) {
          setError(`Permission denied (403): ${err.detail}`);
        } else {
          setError(`${err.detail} (HTTP ${err.status})`);
        }
      } else {
        setError(err instanceof Error ? err.message : "Failed to update status.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section
      aria-label="Case status controls"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
          Workflow Status
        </h2>
        <span className="text-xs text-slate-500">
          Current: <strong>{formatEnumLabel(caseData.status)}</strong>
        </span>
      </div>

      {allowedTargets.length === 0 ? (
        <p className="mt-3 text-xs text-slate-500">
          This case is in terminal status <strong>CLOSED</strong> and cannot transition further.
        </p>
      ) : (
        <form onSubmit={handleSubmit} className="mt-3 space-y-3">
          {error ? (
            <div
              role="alert"
              data-testid="status-error"
              className="space-y-2 rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
            >
              <p>{error}</p>
              {conflictStale ? (
                <button
                  type="button"
                  onClick={() => void onStatusUpdated()}
                  className="rounded border border-red-300 bg-white px-2.5 py-1 font-medium text-red-800 hover:bg-red-100"
                >
                  Reload Latest Case State
                </button>
              ) : null}
            </div>
          ) : null}

          {feedback ? (
            <div
              role="status"
              data-testid="status-success"
              className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
            >
              {feedback}
            </div>
          ) : null}

          <div>
            <label htmlFor="case-next-status" className="block text-xs font-medium text-slate-600">
              Transition To
            </label>
            <select
              id="case-next-status"
              value={targetStatus}
              onChange={(e) => setTargetStatus(e.target.value as CaseStatus)}
              disabled={submitting}
              className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
            >
              {allowedTargets.map((st) => (
                <option key={st} value={st}>
                  {formatEnumLabel(st)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="case-status-reason" className="block text-xs font-medium text-slate-600">
              Reason {requiresReason ? <span className="text-red-700">(Required for P0/P1/Escalated closure)</span> : "(optional)"}
            </label>
            <textarea
              id="case-status-reason"
              rows={2}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              disabled={submitting}
              placeholder="Document investigation findings or closure justification..."
              className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
            />
          </div>

          {blockedHighSeverityClose ? (
            <p
              data-testid="high-sev-closure-warning"
              className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
            >
              Only Support Manager, Ops Lead, or Admin roles may resolve or close P0/P1 or escalated
              cases.
            </p>
          ) : null}

          <button
            type="submit"
            disabled={submitting || !targetStatus || blockedHighSeverityClose}
            className="w-full rounded-md bg-slate-900 px-3 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {submitting ? "Updating status..." : "Update Status"}
          </button>
        </form>
      )}
    </section>
  );
}
