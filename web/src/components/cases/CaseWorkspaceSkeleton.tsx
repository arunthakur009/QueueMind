export function CaseWorkspaceSkeleton() {
  return (
    <div className="mx-auto max-w-7xl space-y-6" data-testid="case-workspace-skeleton">
      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <div className="h-4 w-32 animate-pulse rounded bg-slate-200" />
        <div className="mt-3 h-7 w-2/3 animate-pulse rounded bg-slate-200" />
        <div className="mt-4 flex gap-3">
          <div className="h-6 w-24 animate-pulse rounded bg-slate-100" />
          <div className="h-6 w-24 animate-pulse rounded bg-slate-100" />
          <div className="h-6 w-32 animate-pulse rounded bg-slate-100" />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <div className="h-56 animate-pulse rounded-lg border border-slate-200 bg-white" />
          <div className="h-64 animate-pulse rounded-lg border border-slate-200 bg-white" />
        </div>
        <div className="space-y-6">
          <div className="h-48 animate-pulse rounded-lg border border-slate-200 bg-white" />
          <div className="h-48 animate-pulse rounded-lg border border-slate-200 bg-white" />
        </div>
      </div>
    </div>
  );
}
