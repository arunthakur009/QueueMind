import { formatTimestamp } from "@/lib/badges";
import type { CaseRead } from "@/lib/types";

interface CaseOverviewProps {
  caseData: CaseRead;
  messageCount: number;
}

export function CaseOverview({ caseData, messageCount }: CaseOverviewProps) {
  return (
    <section
      aria-label="Case overview"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
        Case Overview
      </h2>

      <p className="mt-3 whitespace-pre-wrap text-sm text-slate-800">{caseData.description}</p>

      {caseData.latest_customer_request ? (
        <div className="mt-4 rounded-md border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-sm">
          <span className="font-semibold text-amber-900">Latest Customer Request: </span>
          <span className="text-amber-950" data-testid="case-latest-request">
            {caseData.latest_customer_request}
          </span>
        </div>
      ) : null}

      <dl className="mt-4 grid grid-cols-1 gap-4 border-t border-slate-100 pt-4 text-xs sm:grid-cols-3">
        <div>
          <dt className="text-slate-500">Order Reference</dt>
          <dd className="mt-0.5 font-mono font-medium text-slate-900">
            {caseData.order_reference ?? (
              <span className="font-sans italic text-slate-400">Not provided</span>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Product</dt>
          <dd className="mt-0.5 font-medium text-slate-900">
            {caseData.product_name ?? (
              <span className="italic text-slate-400">Not specified</span>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Messages Linked</dt>
          <dd className="mt-0.5 font-medium text-slate-900">{messageCount}</dd>
        </div>
        <div>
          <dt className="text-slate-500">First Received</dt>
          <dd className="mt-0.5 text-slate-700">{formatTimestamp(caseData.first_received_at)}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Last Received</dt>
          <dd className="mt-0.5 text-slate-700">{formatTimestamp(caseData.last_received_at)}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Resolved At</dt>
          <dd className="mt-0.5 text-slate-700">
            {caseData.resolved_at ? formatTimestamp(caseData.resolved_at) : "Unresolved"}
          </dd>
        </div>
      </dl>
    </section>
  );
}
