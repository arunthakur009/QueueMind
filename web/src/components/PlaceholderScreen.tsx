interface PlaceholderScreenProps {
  title: string;
  subtitle: string;
  stageNote: string;
  endpointSummary: readonly string[];
}

export function PlaceholderScreen({
  title,
  subtitle,
  stageNote,
  endpointSummary,
}: PlaceholderScreenProps) {
  return (
    <section className="mx-auto max-w-4xl space-y-6">
      <div>
        <span className="inline-flex rounded bg-slate-200 px-2 py-0.5 text-xs font-medium text-slate-700">
          Stage 3 Authenticated Shell Placeholder
        </span>
        <h1 className="mt-2 text-2xl font-semibold text-slate-900">{title}</h1>
        <p className="mt-1 text-sm text-slate-600">{subtitle}</p>
      </div>

      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
          BFF Integration Readiness
        </h2>
        <p className="mt-2 text-sm text-slate-600">{stageNote}</p>
        <ul className="mt-4 space-y-1.5 text-xs font-mono text-slate-700">
          {endpointSummary.map((endpoint) => (
            <li key={endpoint} className="rounded bg-slate-50 px-3 py-1.5">
              {endpoint}
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
