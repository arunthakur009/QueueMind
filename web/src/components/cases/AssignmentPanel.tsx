"use client";

import { type FormEvent, useState } from "react";
import {
  canOperateApprovals,
  formatEnumLabel,
  SUPPORT_TEAM_OPTIONS,
} from "@/lib/badges";
import { assignCase, BackendApiError } from "@/lib/client-api";
import type { CaseRead, SupportTeam, UserRead, UserRole } from "@/lib/types";

interface AssignmentPanelProps {
  caseData: CaseRead;
  operatorRole: UserRole;
  users: readonly UserRead[];
  usersError: string | null;
  onAssigned: () => Promise<void>;
}

export function AssignmentPanel({
  caseData,
  operatorRole,
  users,
  usersError,
  onAssigned,
}: AssignmentPanelProps) {
  const [team, setTeam] = useState<string>(caseData.assigned_team ?? "");
  const [agent, setAgent] = useState<string>(caseData.assigned_agent ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const authorized = canOperateApprovals(operatorRole);
  const isClosed = caseData.status === "CLOSED";

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) {
      return;
    }
    setError(null);
    setFeedback(null);
    setSubmitting(true);

    try {
      await assignCase(caseData.case_reference, {
        assigned_team: (team || null) as SupportTeam | null,
        assigned_agent: agent || null,
      });
      setFeedback("Case assignment updated.");
      await onAssigned();
    } catch (err) {
      if (err instanceof BackendApiError) {
        if (err.status === 403) {
          setError(
            `Permission denied (403): ${err.detail} Only support managers, ops leads, or admins may assign cases.`,
          );
        } else {
          setError(`${err.detail} (HTTP ${err.status})`);
        }
      } else {
        setError(err instanceof Error ? err.message : "Failed to update assignment.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section
      aria-label="Case assignment"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
        Team & Operator Assignment
      </h2>

      {!authorized ? (
        <p
          data-testid="assignment-rbac-notice"
          className="mt-2 rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600"
        >
          Your role ({formatEnumLabel(operatorRole)}) can view assignment state. FastAPI permits
          reassignment only for Support Manager, Ops Lead, or Admin roles.
        </p>
      ) : null}

      {isClosed ? (
        <p className="mt-2 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          Closed cases cannot be reassigned.
        </p>
      ) : null}

      {usersError && authorized ? (
        <div
          role="alert"
          className="mt-2 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800"
        >
          Operator directory unavailable: {usersError}
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          data-testid="assignment-error"
          className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
        >
          {error}
        </div>
      ) : null}

      {feedback ? (
        <div
          role="status"
          data-testid="assignment-success"
          className="mt-3 rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
        >
          {feedback}
        </div>
      ) : null}

      <form onSubmit={handleSubmit} className="mt-3 space-y-3">
        <div>
          <label htmlFor="assign-team" className="block text-xs font-medium text-slate-600">
            Support Team
          </label>
          <select
            id="assign-team"
            value={team}
            onChange={(e) => setTeam(e.target.value)}
            disabled={!authorized || isClosed || submitting}
            className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-100 disabled:text-slate-500"
          >
            <option value="">Unassigned</option>
            {SUPPORT_TEAM_OPTIONS.map((t) => (
              <option key={t} value={t}>
                {formatEnumLabel(t)}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="assign-agent" className="block text-xs font-medium text-slate-600">
            Assigned Operator
          </label>
          <select
            id="assign-agent"
            value={agent}
            onChange={(e) => setAgent(e.target.value)}
            disabled={!authorized || isClosed || submitting}
            className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-100 disabled:text-slate-500"
          >
            <option value="">Unassigned</option>
            {users.map((u) => (
              <option key={u.id} value={u.username}>
                {u.display_name} (@{u.username} · {formatEnumLabel(u.role)})
              </option>
            ))}
            {caseData.assigned_agent &&
            !users.some((u) => u.username === caseData.assigned_agent) ? (
              <option value={caseData.assigned_agent}>@{caseData.assigned_agent}</option>
            ) : null}
          </select>
        </div>

        <button
          type="submit"
          disabled={!authorized || isClosed || submitting}
          className="w-full rounded-md bg-slate-900 px-3 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
        >
          {submitting ? "Saving assignment..." : "Update Assignment"}
        </button>
      </form>
    </section>
  );
}
