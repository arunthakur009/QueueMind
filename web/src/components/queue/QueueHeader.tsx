import { formatTimestamp } from "@/lib/badges";
import type { QueueSummaryResponse } from "@/lib/types";

interface QueueHeaderProps {
  matchingCount: number;
  summary: QueueSummaryResponse | null;
  summaryError: string | null;
  loading: boolean;
  lastRefreshedAt: string | null;
  onRefresh: () => void;
}

export function QueueHeader({
  matchingCount,
  summary,
  summaryError,
  loading,
  lastRefreshedAt,
  onRefresh,
}: QueueHeaderProps) {
  const openCases = summary
    ? summary.total_cases - (summary.by_status["RESOLVED"] ?? 0) - (summary.by_status["CLOSED"] ?? 0)
    : null;
  const p0Count = summary ? (summary.by_priority["P0_CRITICAL"] ?? 0) : null;
  const p1Count = summary ? (summary.by_priority["P1_HIGH"] ?? 0) : null;
  const criticalHighCount = p0Count !== null && p1Count !== null ? p0Count + p1Count : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Prioritised Complaint Queue</h1>
          <p className="mt-1 text-sm text-slate-600">
            Safety-first complaint triage ordered by backend risk priority and arrival chronology.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div className="text-right text-xs text-slate-500">
            <span className="block font-medium text-slate-600">Last refreshed</span>
            <span data-testid="queue-last-refreshed">{formatTimestamp(lastRefreshedAt)}</span>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="rounded-md border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loading ? "Refreshing..." : "Refresh queue"}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Matching Cases
          </p>
          <p className="mt-1 text-2xl font-semibold text-slate-900" data-testid="summary-matching-cases">
            {matchingCount}
          </p>
          <p className="mt-1 text-xs text-slate-500">For active queue filters</p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Open Cases (Tenant)
          </p>
          <p className="mt-1 text-2xl font-semibold text-slate-900" data-testid="summary-open-cases">
            {openCases !== null ? openCases : summaryError ? "Unavailable" : "—"}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {summary ? `${summary.total_cases} total tenant cases` : "From analytics summary"}
          </p>
        </div>

        <div className="rounded-lg border border-red-200 bg-red-50/40 p-4 shadow-sm">
          <p className="text-xs font-medium uppercase tracking-wide text-red-800">
            Critical / High (P0 + P1)
          </p>
          <p className="mt-1 text-2xl font-semibold text-red-900" data-testid="summary-critical-high">
            {criticalHighCount !== null ? criticalHighCount : summaryError ? "Unavailable" : "—"}
          </p>
          <p className="mt-1 text-xs text-red-700">
            {p0Count !== null && p1Count !== null
              ? `${p0Count} P0 Critical · ${p1Count} P1 High`
              : "Authoritative backend priority counts"}
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Pending Approvals
          </p>
          <p className="mt-1 text-2xl font-semibold text-slate-900" data-testid="summary-pending-approvals">
            {summary ? summary.pending_approvals_count : summaryError ? "Unavailable" : "—"}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {summary
              ? `${summary.requires_human_review_count} cases flagged for human review`
              : "From analytics summary"}
          </p>
        </div>
      </div>
    </div>
  );
}
