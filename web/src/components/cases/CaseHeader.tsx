import Link from "next/link";
import {
  formatEnumLabel,
  formatTimestamp,
  getPriorityMeta,
  getStatusBadgeClass,
} from "@/lib/badges";
import type { CaseRead } from "@/lib/types";

interface CaseHeaderProps {
  caseData: CaseRead;
  backHref: string;
  refreshing: boolean;
  onRefresh: () => void;
}

export function CaseHeader({
  caseData,
  backHref,
  refreshing,
  onRefresh,
}: CaseHeaderProps) {
  const priorityMeta = getPriorityMeta(caseData.priority);

  return (
    <header
      className={`rounded-lg border bg-white p-6 shadow-sm ${
        caseData.priority === "P0_CRITICAL"
          ? "border-red-300 ring-1 ring-red-200"
          : caseData.priority === "P1_HIGH"
            ? "border-orange-300"
            : "border-slate-200"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href={backHref}
          className="inline-flex items-center gap-1 text-xs font-medium text-slate-600 hover:text-slate-900"
        >
          ← Back to Queue
        </Link>

        <button
          type="button"
          onClick={onRefresh}
          disabled={refreshing}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
        >
          {refreshing ? "Refreshing..." : "Refresh Case"}
        </button>
      </div>

      <div className="mt-4 flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-sm font-semibold text-slate-900">
              {caseData.case_reference}
            </span>
            <span
              data-testid="case-header-priority"
              className={`inline-flex rounded px-2.5 py-0.5 text-xs ${priorityMeta.badgeClass}`}
            >
              {priorityMeta.label}
            </span>
            <span
              data-testid="case-header-status"
              className={`inline-flex rounded px-2.5 py-0.5 text-xs font-medium ${getStatusBadgeClass(caseData.status)}`}
            >
              {formatEnumLabel(caseData.status)}
            </span>
            <span className="inline-flex rounded border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700">
              {formatEnumLabel(caseData.category)}
            </span>
          </div>

          <h1 className="text-xl font-semibold text-slate-900">{caseData.title}</h1>
        </div>

        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-xs">
          <div>
            <dt className="text-slate-500">Assigned Team</dt>
            <dd className="font-medium text-slate-900" data-testid="case-header-team">
              {caseData.assigned_team ? formatEnumLabel(caseData.assigned_team) : "Unassigned"}
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Assigned Operator</dt>
            <dd className="font-medium text-slate-900" data-testid="case-header-agent">
              {caseData.assigned_agent ? `@${caseData.assigned_agent}` : "Unassigned"}
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Created</dt>
            <dd className="text-slate-700">{formatTimestamp(caseData.created_at)}</dd>
          </div>
          <div>
            <dt className="text-slate-500">Updated</dt>
            <dd className="text-slate-700">{formatTimestamp(caseData.updated_at)}</dd>
          </div>
        </dl>
      </div>
    </header>
  );
}
