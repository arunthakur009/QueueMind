import { formatTimestamp } from "@/lib/badges";
import type { AuditLogDetailRead } from "@/lib/types";

interface CaseAuditTimelineProps {
  events: readonly AuditLogDetailRead[];
  error: string | null;
}

const SENSITIVE_KEY_PATTERN = /(password|secret|token|authorization|api_key|jwt)/i;

function sanitizeDetails(details: Record<string, unknown>): Record<string, unknown> {
  const sanitized: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(details)) {
    if (SENSITIVE_KEY_PATTERN.test(key)) {
      sanitized[key] = "[REDACTED]";
    } else if (value && typeof value === "object" && !Array.isArray(value)) {
      sanitized[key] = sanitizeDetails(value as Record<string, unknown>);
    } else {
      sanitized[key] = value;
    }
  }
  return sanitized;
}

export function CaseAuditTimeline({ events, error }: CaseAuditTimelineProps) {
  return (
    <section
      aria-label="Case audit timeline"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
          Case Audit Timeline
        </h2>
        <span className="text-xs text-slate-500">{events.length} ledger events</span>
      </div>

      {error ? (
        <div
          role="alert"
          className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
        >
          Unable to load audit timeline: {error}
        </div>
      ) : events.length === 0 ? (
        <p className="mt-3 text-sm italic text-slate-500">
          No audit events recorded for this case yet.
        </p>
      ) : (
        <ol className="mt-4 space-y-3" data-testid="case-audit-events">
          {events.map((event) => {
            const safeDetails = sanitizeDetails(event.details ?? {});
            return (
              <li
                key={event.id}
                className="rounded-md border border-slate-200 bg-slate-50/70 p-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    {event.sequence_number !== null ? (
                      <span className="rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                        #{event.sequence_number}
                      </span>
                    ) : null}
                    <span className="font-mono font-semibold text-slate-900">{event.action}</span>
                    <span className="text-slate-600">
                      by {event.actor_type}
                      {event.actor_id ? ` (${event.actor_id})` : ""}
                    </span>
                  </div>
                  <time className="text-slate-500" dateTime={event.created_at}>
                    {formatTimestamp(event.created_at)}
                  </time>
                </div>

                {event.target_type || event.target_id ? (
                  <p className="mt-1 text-[11px] text-slate-600">
                    Target: {event.target_type ?? "entity"}{" "}
                    <span className="font-mono">{event.target_id ?? "—"}</span>
                  </p>
                ) : null}

                {Object.keys(safeDetails).length > 0 ? (
                  <pre className="mt-2 overflow-x-auto rounded border border-slate-200 bg-white p-2 font-mono text-[11px] text-slate-700">
                    {JSON.stringify(safeDetails, null, 2)}
                  </pre>
                ) : null}

                {event.record_hash ? (
                  <p className="mt-1.5 font-mono text-[10px] text-slate-400">
                    hash {event.record_hash.slice(0, 16)}…
                    {event.prev_hash ? ` ← prev ${event.prev_hash.slice(0, 12)}…` : " (genesis)"}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
