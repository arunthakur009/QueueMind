import Link from "next/link";
import {
  formatChannelLabel,
  formatEnumLabel,
  formatTimestamp,
  getPriorityMeta,
  getStatusBadgeClass,
  SAFETY_RISK_TYPES,
} from "@/lib/badges";
import type { QueueItemResponse } from "@/lib/types";

interface QueueTableProps {
  items: readonly QueueItemResponse[];
  totalMatching: number;
  page: number;
  pageSize: number;
  loading: boolean;
  hasActiveFilters: boolean;
  returnQuery: string;
  onPageChange: (nextPage: number) => void;
  onPageSizeChange: (nextSize: number) => void;
  onNavigateCase: (caseRef: string) => void;
  onClearFilters: () => void;
}

export function QueueTable({
  items,
  totalMatching,
  page,
  pageSize,
  loading,
  hasActiveFilters,
  returnQuery,
  onPageChange,
  onPageSizeChange,
  onNavigateCase,
  onClearFilters,
}: QueueTableProps) {
  const totalPages = Math.max(1, Math.ceil(totalMatching / pageSize));
  const startIndex = totalMatching === 0 ? 0 : (page - 1) * pageSize + 1;
  const endIndex = Math.min(totalMatching, page * pageSize);

  const buildCaseHref = (caseRef: string) =>
    `/cases/${encodeURIComponent(caseRef)}${returnQuery ? `?from=${encodeURIComponent(returnQuery)}` : ""}`;

  if (loading && totalMatching === 0) {
    return (
      <div
        data-testid="queue-loading-skeleton"
        className="space-y-2 rounded-lg border border-slate-200 bg-white p-6 shadow-sm"
      >
        <div className="h-4 w-48 animate-pulse rounded bg-slate-200" />
        <div className="h-10 w-full animate-pulse rounded bg-slate-100" />
        <div className="h-10 w-full animate-pulse rounded bg-slate-100" />
        <div className="h-10 w-full animate-pulse rounded bg-slate-100" />
      </div>
    );
  }

  if (totalMatching === 0) {
    return (
      <div
        data-testid="queue-empty-state"
        className="rounded-lg border border-slate-200 bg-white p-10 text-center shadow-sm"
      >
        <p className="text-base font-medium text-slate-900">
          {hasActiveFilters ? "No complaints match the current filters." : "No complaints in queue."}
        </p>
        <p className="mt-1 text-sm text-slate-500">
          {hasActiveFilters
            ? "Adjust or clear your search criteria to view additional cases."
            : "Inbound consolidated cases will appear here when created."}
        </p>
        {hasActiveFilters ? (
          <button
            type="button"
            onClick={onClearFilters}
            className="mt-4 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Clear all filters
          </button>
        ) : null}
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
          <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-600">
            <tr>
              <th className="px-4 py-3">Case Ref</th>
              <th className="px-4 py-3">Priority</th>
              <th className="px-4 py-3">Channel</th>
              <th className="px-4 py-3">Customer</th>
              <th className="px-4 py-3">Subject</th>
              <th className="px-4 py-3">Category</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Risk</th>
              <th className="px-4 py-3">Assigned Team</th>
              <th className="px-4 py-3">Assigned Operator</th>
              <th className="px-4 py-3">Updated</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 bg-white">
            {items.map((item) => {
              const {
                case: c,
                customer_name,
                message_count,
                latest_assessment,
                channels = [],
                latest_channel,
                conversation_ref,
                customer_identity_verified,
                has_attachments,
                attachment_count = 0,
              } = item;
              const priorityMeta = getPriorityMeta(c.priority);
              const riskTypes = latest_assessment?.risk_types ?? [];
              const hasSafetyRisk =
                c.priority === "P0_CRITICAL" ||
                riskTypes.some((risk) => SAFETY_RISK_TYPES.has(risk));
              const displayChannels =
                channels.length > 0 ? channels : latest_channel ? [latest_channel] : [];

              return (
                <tr
                  key={c.id}
                  data-testid={`queue-row-${c.case_reference}`}
                  onClick={() => onNavigateCase(c.case_reference)}
                  className={`cursor-pointer transition ${priorityMeta.rowClass}`}
                >
                  <td className="whitespace-nowrap px-4 py-3 font-mono text-xs font-semibold text-slate-900">
                    <Link
                      href={buildCaseHref(c.case_reference)}
                      onClick={(e) => e.stopPropagation()}
                      className="underline decoration-slate-300 underline-offset-2 hover:text-amber-700"
                    >
                      {c.case_reference}
                    </Link>
                    <span className="ml-1.5 font-sans font-normal text-slate-500">
                      ({message_count})
                    </span>
                  </td>

                  <td className="whitespace-nowrap px-4 py-3">
                    <span
                      data-testid={`priority-badge-${c.case_reference}`}
                      className={`inline-flex items-center rounded px-2 py-0.5 text-xs ${priorityMeta.badgeClass}`}
                    >
                      {priorityMeta.label}
                    </span>
                  </td>

                  <td className="px-4 py-3 text-xs" data-testid={`queue-channels-${c.case_reference}`}>
                    <div className="flex flex-wrap items-center gap-1">
                      {displayChannels.length > 0 ? (
                        displayChannels.map((ch) => (
                          <span
                            key={ch}
                            className="inline-flex rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-700"
                          >
                            {formatChannelLabel(ch)}
                          </span>
                        ))
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                      {has_attachments || attachment_count > 0 ? (
                        <span className="inline-flex rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
                          {attachment_count > 0 ? `Attachments (${attachment_count})` : "Attachment"}
                        </span>
                      ) : null}
                    </div>
                    {conversation_ref ? (
                      <p
                        className="mt-0.5 max-w-[160px] truncate font-mono text-[10px] text-slate-500"
                        title={`Thread: ${conversation_ref}`}
                      >
                        Thread: {conversation_ref}
                      </p>
                    ) : null}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                    <div>
                      {customer_name ?? (
                        <span className="italic text-slate-400">Unidentified</span>
                      )}
                    </div>
                    {typeof customer_identity_verified === "boolean" ? (
                      <span
                        data-testid={`identity-badge-${c.case_reference}`}
                        className={`mt-0.5 inline-flex rounded px-1.5 py-0.5 text-[10px] font-medium ${
                          customer_identity_verified
                            ? "bg-emerald-50 text-emerald-700"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {customer_identity_verified ? "Verified ID" : "Unverified ID"}
                      </span>
                    ) : null}
                  </td>

                  <td className="max-w-xs px-4 py-3">
                    <p className="truncate font-medium text-slate-900" title={c.title}>
                      {c.title}
                    </p>
                    {c.latest_customer_request ? (
                      <p className="truncate text-xs text-slate-500" title={c.latest_customer_request}>
                        Latest: {c.latest_customer_request}
                      </p>
                    ) : null}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 text-xs font-medium text-slate-700">
                    {formatEnumLabel(c.category)}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3">
                    <span
                      className={`inline-flex rounded px-2 py-0.5 text-xs font-medium ${getStatusBadgeClass(c.status)}`}
                    >
                      {formatEnumLabel(c.status)}
                    </span>
                  </td>

                  <td className="px-4 py-3 text-xs">
                    {latest_assessment ? (
                      <div className="space-y-1">
                        {riskTypes.length > 0 ? (
                          <div className="flex flex-wrap gap-1">
                            {riskTypes.slice(0, 2).map((risk) => (
                              <span
                                key={risk}
                                className={`inline-flex rounded px-1.5 py-0.5 text-[11px] font-medium ${
                                  SAFETY_RISK_TYPES.has(risk)
                                    ? "bg-red-100 text-red-800"
                                    : "bg-slate-100 text-slate-700"
                                }`}
                              >
                                {formatEnumLabel(risk)}
                              </span>
                            ))}
                            {riskTypes.length > 2 ? (
                              <span className="text-[11px] text-slate-500">
                                +{riskTypes.length - 2}
                              </span>
                            ) : null}
                          </div>
                        ) : (
                          <span className="text-slate-500">No risk flags</span>
                        )}
                        {latest_assessment.requires_human_review ? (
                          <span
                            className={`block text-[11px] font-medium ${
                              hasSafetyRisk ? "text-red-700" : "text-amber-700"
                            }`}
                          >
                            Human review required
                          </span>
                        ) : null}
                      </div>
                    ) : (
                      <span className="italic text-slate-400">Not assessed</span>
                    )}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-700">
                    {c.assigned_team ? (
                      formatEnumLabel(c.assigned_team)
                    ) : (
                      <span className="text-slate-400">Unassigned</span>
                    )}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-700">
                    {c.assigned_agent ? (
                      <span className="font-mono">@{c.assigned_agent}</span>
                    ) : (
                      <span className="text-slate-400">Unassigned</span>
                    )}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                    {formatTimestamp(c.updated_at)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600">
        <div>
          Showing <span className="font-medium text-slate-900">{startIndex}</span>–
          <span className="font-medium text-slate-900">{endIndex}</span> of{" "}
          <span className="font-medium text-slate-900">{totalMatching}</span> matching cases
        </div>

        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1.5">
            <span>Rows:</span>
            <select
              aria-label="Rows per page"
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900"
            >
              <option value={10}>10</option>
              <option value={25}>25</option>
              <option value={50}>50</option>
            </select>
          </label>

          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => onPageChange(page - 1)}
              className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Previous
            </button>
            <span className="px-2" data-testid="queue-page-indicator">
              Page {page} of {totalPages}
            </span>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => onPageChange(page + 1)}
              className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
