import { formatChannelLabel, formatTimestamp } from "@/lib/badges";
import type { CustomerRead } from "@/lib/types";

interface CustomerPanelProps {
  customer: CustomerRead | null;
}

export function CustomerPanel({ customer }: CustomerPanelProps) {
  if (!customer) {
    return (
      <section
        aria-label="Customer information"
        className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
      >
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
          Customer & Identity
        </h2>
        <p className="mt-3 text-sm italic text-slate-500">
          Unidentified customer (no verified customer record linked to this case).
        </p>
      </section>
    );
  }

  const hasUnverifiedIdentities = customer.identities.some((ident) => !ident.verified);

  return (
    <section
      aria-label="Customer information"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
          Customer & Identity
        </h2>
        <span className="font-mono text-[11px] text-slate-400">
          ID {customer.id.slice(0, 8)}
        </span>
      </div>

      <p className="mt-3 text-base font-semibold text-slate-900" data-testid="customer-display-name">
        {customer.display_name}
      </p>

      <dl className="mt-3 space-y-1.5 text-xs">
        <div className="flex justify-between gap-2">
          <dt className="text-slate-500">Email</dt>
          <dd className="font-medium text-slate-800">
            {customer.email ?? <span className="italic text-slate-400">Not provided</span>}
          </dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-slate-500">Phone</dt>
          <dd className="font-medium text-slate-800">
            {customer.phone ?? <span className="italic text-slate-400">Not provided</span>}
          </dd>
        </div>
      </dl>

      <div className="mt-4 border-t border-slate-100 pt-3">
        <h3 className="text-xs font-semibold text-slate-600">Channel Identities</h3>
        {customer.identities.length === 0 ? (
          <p className="mt-1.5 text-xs italic text-slate-400">
            No channel identities recorded.
          </p>
        ) : (
          <ul className="mt-2 space-y-2" data-testid="customer-identities-list">
            {customer.identities.map((identity) => (
              <li
                key={identity.id}
                className="flex items-center justify-between gap-2 rounded border border-slate-100 bg-slate-50 px-2.5 py-2 text-xs"
              >
                <div className="min-w-0">
                  <span className="font-medium text-slate-700">
                    {formatChannelLabel(identity.channel)}
                  </span>
                  <span className="mx-1.5 text-slate-300">·</span>
                  <span className="break-all font-mono text-slate-900">
                    {identity.external_identifier}
                  </span>
                  <span className="block text-[11px] text-slate-400">
                    Recorded {formatTimestamp(identity.created_at)}
                  </span>
                </div>

                <span
                  className={`shrink-0 rounded px-2 py-0.5 text-[11px] font-medium ${
                    identity.verified
                      ? "border border-emerald-200 bg-emerald-50 text-emerald-800"
                      : "border border-amber-200 bg-amber-50 text-amber-800"
                  }`}
                >
                  {identity.verified ? "Verified" : "Unverified"}
                </span>
              </li>
            ))}
          </ul>
        )}

        {hasUnverifiedIdentities ? (
          <p className="mt-2 text-[11px] text-amber-800">
            Unverified social handles or sender names are not treated as verified account
            ownership.
          </p>
        ) : null}
      </div>
    </section>
  );
}
