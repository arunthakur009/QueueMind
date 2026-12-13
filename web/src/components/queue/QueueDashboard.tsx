"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CASE_CATEGORY_OPTIONS,
  CASE_STATUS_OPTIONS,
  PRIORITY_OPTIONS,
} from "@/lib/badges";
import { BackendApiError, fetchQueue, fetchQueueSummary } from "@/lib/client-api";
import type {
  CaseCategory,
  CaseStatus,
  Priority,
  QueueItemResponse,
  QueueSummaryResponse,
} from "@/lib/types";
import { QueueFilters } from "./QueueFilters";
import { QueueHeader } from "./QueueHeader";
import { QueueTable } from "./QueueTable";

const DEFAULT_PAGE_SIZE = 10;
const SEARCH_DEBOUNCE_MS = 300;

function parsePriority(raw: string | null): Priority | "" {
  return raw && (PRIORITY_OPTIONS as readonly string[]).includes(raw) ? (raw as Priority) : "";
}

function parseStatus(raw: string | null): CaseStatus | "" {
  return raw && (CASE_STATUS_OPTIONS as readonly string[]).includes(raw) ? (raw as CaseStatus) : "";
}

function parseCategory(raw: string | null): CaseCategory | "" {
  return raw && (CASE_CATEGORY_OPTIONS as readonly string[]).includes(raw)
    ? (raw as CaseCategory)
    : "";
}

function parsePositiveInt(raw: string | null, fallback: number): number {
  if (!raw) {
    return fallback;
  }
  const num = Number(raw);
  return Number.isInteger(num) && num >= 1 ? num : fallback;
}

export function QueueDashboard() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const urlSearch = searchParams.get("search") ?? "";
  const urlPriority = parsePriority(searchParams.get("priority"));
  const urlStatus = parseStatus(searchParams.get("status"));
  const urlCategory = parseCategory(searchParams.get("category"));
  const urlPage = parsePositiveInt(searchParams.get("page"), 1);
  const urlPageSize = [10, 25, 50].includes(parsePositiveInt(searchParams.get("pageSize"), 10))
    ? parsePositiveInt(searchParams.get("pageSize"), 10)
    : DEFAULT_PAGE_SIZE;

  const [draftSearch, setDraftSearch] = useState<string | null>(null);
  const searchInput = draftSearch ?? urlSearch;
  const [items, setItems] = useState<QueueItemResponse[]>([]);
  const [summary, setSummary] = useState<QueueSummaryResponse | null>(null);
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const updateUrlParams = useCallback(
    (updates: {
      search?: string;
      priority?: Priority | "";
      status?: CaseStatus | "";
      category?: CaseCategory | "";
      page?: number;
      pageSize?: number;
    }) => {
      const next = new URLSearchParams(searchParams.toString());
      const apply = (key: string, value: string | undefined) => {
        if (!value) {
          next.delete(key);
        } else {
          next.set(key, value);
        }
      };

      if ("search" in updates) {
        apply("search", updates.search?.trim() || undefined);
      }
      if ("priority" in updates) {
        apply("priority", updates.priority || undefined);
      }
      if ("status" in updates) {
        apply("status", updates.status || undefined);
      }
      if ("category" in updates) {
        apply("category", updates.category || undefined);
      }
      if ("page" in updates) {
        if (!updates.page || updates.page <= 1) {
          next.delete("page");
        } else {
          next.set("page", String(updates.page));
        }
      }
      if ("pageSize" in updates) {
        if (!updates.pageSize || updates.pageSize === DEFAULT_PAGE_SIZE) {
          next.delete("pageSize");
        } else {
          next.set("pageSize", String(updates.pageSize));
        }
      }

      const qs = next.toString();
      router.replace(qs ? `/?${qs}` : "/");
    },
    [router, searchParams],
  );

  // Debounce search text -> URL query param sync
  useEffect(() => {
    if (draftSearch === null) {
      return;
    }
    const timer = setTimeout(() => {
      updateUrlParams({ search: draftSearch, page: 1 });
      setDraftSearch(null);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [draftSearch, updateUrlParams]);

  const fetchLatestQueueSnapshot = useCallback(
    async (signal: AbortSignal) => {
      const [queueResult, summaryResult] = await Promise.allSettled([
        fetchQueue(
          {
            priority: urlPriority || undefined,
            status: urlStatus || undefined,
            category: urlCategory || undefined,
            search: urlSearch || undefined,
          },
          signal,
        ),
        fetchQueueSummary(signal),
      ]);
      return { queueResult, summaryResult };
    },
    [urlPriority, urlStatus, urlCategory, urlSearch],
  );

  const commitQueueSnapshot = useCallback(
    (
      signal: AbortSignal,
      snapshot: Awaited<ReturnType<typeof fetchLatestQueueSnapshot>>,
    ) => {
      if (signal.aborted) {
        return;
      }
      const { queueResult, summaryResult } = snapshot;

      if (queueResult.status === "fulfilled") {
        setItems(queueResult.value);
        setLastRefreshedAt(new Date().toISOString());
        setError(null);
      } else {
        const reason = queueResult.reason;
        const message =
          reason instanceof BackendApiError
            ? `${reason.detail} (HTTP ${reason.status})`
            : reason instanceof Error
              ? reason.message
              : "Failed to load complaint queue.";
        setError(message);
      }

      if (summaryResult.status === "fulfilled") {
        setSummary(summaryResult.value);
        setSummaryError(null);
      } else {
        const reason = summaryResult.reason;
        setSummaryError(
          reason instanceof BackendApiError
            ? reason.detail
            : "Queue analytics summary unavailable",
        );
      }

      setLoading(false);
    },
    [],
  );

  useEffect(() => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    void fetchLatestQueueSnapshot(controller.signal).then((snapshot) =>
      commitQueueSnapshot(controller.signal, snapshot),
    );
    return () => {
      controller.abort();
    };
  }, [fetchLatestQueueSnapshot, commitQueueSnapshot]);

  function handleRefreshClick() {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    void fetchLatestQueueSnapshot(controller.signal).then((snapshot) =>
      commitQueueSnapshot(controller.signal, snapshot),
    );
  }

  const hasActiveFilters = Boolean(urlSearch || urlPriority || urlStatus || urlCategory);
  const totalMatching = items.length;
  const totalPages = Math.max(1, Math.ceil(totalMatching / urlPageSize));
  const clampedPage = Math.min(urlPage, totalPages);

  const pageItems = useMemo(() => {
    const offset = (clampedPage - 1) * urlPageSize;
    return items.slice(offset, offset + urlPageSize);
  }, [items, clampedPage, urlPageSize]);

  const p0ItemsVisibleInMatch = useMemo(
    () => items.filter((entry) => entry.case.priority === "P0_CRITICAL"),
    [items],
  );

  const returnQuery = searchParams.toString();

  function handleClearFilters() {
    setDraftSearch(null);
    router.replace("/");
  }

  function handleNavigateCase(caseRef: string) {
    const suffix = returnQuery ? `?from=${encodeURIComponent(returnQuery)}` : "";
    router.push(`/cases/${encodeURIComponent(caseRef)}${suffix}`);
  }

  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <QueueHeader
        matchingCount={totalMatching}
        summary={summary}
        summaryError={summaryError}
        loading={loading}
        lastRefreshedAt={lastRefreshedAt}
        onRefresh={handleRefreshClick}
      />

      {p0ItemsVisibleInMatch.length > 0 ? (
        <div
          role="status"
          data-testid="p0-safety-banner"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-900"
        >
          <div>
            <span className="font-semibold">
              Immediate Safety Attention ({p0ItemsVisibleInMatch.length} P0 Critical):
            </span>{" "}
            {p0ItemsVisibleInMatch.map((entry) => entry.case.case_reference).join(", ")} flagged by
            the deterministic safety override.
          </div>
          <button
            type="button"
            onClick={() => handleNavigateCase(p0ItemsVisibleInMatch[0]!.case.case_reference)}
            className="rounded border border-red-400 bg-white px-3 py-1 text-xs font-semibold text-red-800 hover:bg-red-100"
          >
            Inspect {p0ItemsVisibleInMatch[0]!.case.case_reference}
          </button>
        </div>
      ) : null}

      <QueueFilters
        searchInput={searchInput}
        priority={urlPriority}
        status={urlStatus}
        category={urlCategory}
        hasActiveFilters={hasActiveFilters}
        loading={loading}
        onSearchChange={setDraftSearch}
        onPriorityChange={(val) => {
          setLoading(true);
          updateUrlParams({ priority: val, page: 1 });
        }}
        onStatusChange={(val) => {
          setLoading(true);
          updateUrlParams({ status: val, page: 1 });
        }}
        onCategoryChange={(val) => {
          setLoading(true);
          updateUrlParams({ category: val, page: 1 });
        }}
        onClearAll={handleClearFilters}
      />

      {error ? (
        <div
          role="alert"
          data-testid="queue-error-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={handleRefreshClick}
            className="rounded border border-red-300 bg-white px-3 py-1 text-xs font-medium text-red-800 hover:bg-red-100"
          >
            Retry
          </button>
        </div>
      ) : null}

      <QueueTable
        items={pageItems}
        totalMatching={totalMatching}
        page={clampedPage}
        pageSize={urlPageSize}
        loading={loading}
        hasActiveFilters={hasActiveFilters}
        returnQuery={returnQuery}
        onPageChange={(nextPage) => updateUrlParams({ page: nextPage })}
        onPageSizeChange={(nextSize) => updateUrlParams({ pageSize: nextSize, page: 1 })}
        onNavigateCase={handleNavigateCase}
        onClearFilters={handleClearFilters}
      />
    </div>
  );
}
