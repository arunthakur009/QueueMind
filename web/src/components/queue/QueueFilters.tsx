import {
  CASE_CATEGORY_OPTIONS,
  CASE_STATUS_OPTIONS,
  formatEnumLabel,
  PRIORITY_OPTIONS,
} from "@/lib/badges";
import type { CaseCategory, CaseStatus, Priority } from "@/lib/types";

interface QueueFiltersProps {
  searchInput: string;
  priority: Priority | "";
  status: CaseStatus | "";
  category: CaseCategory | "";
  hasActiveFilters: boolean;
  loading: boolean;
  onSearchChange: (value: string) => void;
  onPriorityChange: (value: Priority | "") => void;
  onStatusChange: (value: CaseStatus | "") => void;
  onCategoryChange: (value: CaseCategory | "") => void;
  onClearAll: () => void;
}

export function QueueFilters({
  searchInput,
  priority,
  status,
  category,
  hasActiveFilters,
  loading,
  onSearchChange,
  onPriorityChange,
  onStatusChange,
  onCategoryChange,
  onClearAll,
}: QueueFiltersProps) {
  return (
    <section
      aria-label="Queue filters"
      className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
    >
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-5">
        <div className="lg:col-span-2">
          <label htmlFor="queue-search" className="block text-xs font-medium text-slate-600">
            Search
          </label>
          <input
            id="queue-search"
            type="search"
            value={searchInput}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Case ref, customer, subject, order or product..."
            className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
          />
        </div>

        <div>
          <label htmlFor="queue-priority" className="block text-xs font-medium text-slate-600">
            Priority
          </label>
          <select
            id="queue-priority"
            value={priority}
            onChange={(e) => onPriorityChange(e.target.value as Priority | "")}
            className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
          >
            <option value="">All priorities</option>
            {PRIORITY_OPTIONS.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="queue-status" className="block text-xs font-medium text-slate-600">
            Status
          </label>
          <select
            id="queue-status"
            value={status}
            onChange={(e) => onStatusChange(e.target.value as CaseStatus | "")}
            className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
          >
            <option value="">All statuses</option>
            {CASE_STATUS_OPTIONS.map((opt) => (
              <option key={opt} value={opt}>
                {formatEnumLabel(opt)}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="queue-category" className="block text-xs font-medium text-slate-600">
            Category
          </label>
          <select
            id="queue-category"
            value={category}
            onChange={(e) => onCategoryChange(e.target.value as CaseCategory | "")}
            className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
          >
            <option value="">All categories</option>
            {CASE_CATEGORY_OPTIONS.map((opt) => (
              <option key={opt} value={opt}>
                {formatEnumLabel(opt)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="text-slate-500">
          {loading ? (
            <span data-testid="queue-filtering-indicator" className="font-medium text-amber-700">
              Updating queue results...
            </span>
          ) : (
            <span>Filters synchronize with URL search parameters.</span>
          )}
        </div>

        {hasActiveFilters ? (
          <button
            type="button"
            onClick={onClearAll}
            className="font-medium text-slate-700 underline hover:text-slate-900"
          >
            Clear all filters
          </button>
        ) : null}
      </div>
    </section>
  );
}
