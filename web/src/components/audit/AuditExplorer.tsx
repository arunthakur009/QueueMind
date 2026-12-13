"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useOperatorPrincipal } from "@/components/OperatorContext";
import {
  canAccessGlobalAudit,
  formatEnumLabel,
  formatTimestamp,
  sanitizeAuditDetails,
} from "@/lib/badges";
import { BackendApiError, fetchAuditLogs, verifyAuditChain } from "@/lib/client-api";
import type {
  AuditLogDetailRead,
  AuditLogListResponse,
  AuditVerificationResponse,
  OperatorPrincipal,
} from "@/lib/types";

interface AuditExplorerProps {
  principalOverride?: OperatorPrincipal;
}

const DEFAULT_LIMIT = 25;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function AuditExplorer({ principalOverride }: AuditExplorerProps) {
  const contextPrincipal = useOperatorPrincipal();
  const principal = principalOverride ?? contextPrincipal;
  const authorized = principal ? canAccessGlobalAudit(principal.role) : false;

  const [actionInput, setActionInput] = useState("");
  const [caseIdInput, setCaseIdInput] = useState("");
  const [actorIdInput, setActorIdInput] = useState("");
  const [appliedFilters, setAppliedFilters] = useState<{
    action?: string;
    case_id?: string;
    actor_id?: string;
  }>({});
  const [filterValidationError, setFilterValidationError] = useState<string | null>(null);
  const [limit, setLimit] = useState(DEFAULT_LIMIT);
  const [offset, setOffset] = useState(0);

  const [logPage, setLogPage] = useState<AuditLogListResponse | null>(null);
  const [selectedEvent, setSelectedEvent] = useState<AuditLogDetailRead | null>(null);
  const [loading, setLoading] = useState(authorized);
  const [error, setError] = useState<string | null>(null);
  const [forbiddenDetail, setForbiddenDetail] = useState<string | null>(null);

  const [verifying, setVerifying] = useState(false);
  const [verifyResult, setVerifyResult] = useState<AuditVerificationResponse | null>(null);
  const [verifiedAt, setVerifiedAt] = useState<string | null>(null);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const verifyAbortRef = useRef<AbortController | null>(null);

  const loadAuditSnapshot = useCallback(
    async (signal: AbortSignal) => {
      if (!authorized) {
        return { skipped: true as const };
      }
      const res = await fetchAuditLogs(
        {
          action: appliedFilters.action,
          case_id: appliedFilters.case_id,
          actor_id: appliedFilters.actor_id,
          limit,
          offset,
        },
        signal,
      );
      return { skipped: false as const, res };
    },
    [authorized, appliedFilters, limit, offset],
  );

  const commitAuditSnapshot = useCallback(
    (
      signal: AbortSignal,
      outcome: { ok: true; data: AuditLogListResponse } | { ok: false; err: unknown },
    ) => {
      if (signal.aborted) {
        return;
      }
      if (outcome.ok) {
        setLogPage(outcome.data);
        setError(null);
        setForbiddenDetail(null);
        setSelectedEvent((prev) =>
          prev && outcome.data.items.some((item) => item.id === prev.id)
            ? outcome.data.items.find((item) => item.id === prev.id) ?? null
            : outcome.data.items[0] ?? null,
        );
      } else {
        const err = outcome.err;
        if (err instanceof BackendApiError) {
          if (err.status === 403) {
            setForbiddenDetail(err.detail);
          } else {
            setError(`${err.detail} (HTTP ${err.status})`);
          }
        } else {
          setError(err instanceof Error ? err.message : "Failed to load audit logs.");
        }
      }
      setLoading(false);
    },
    [],
  );

  useEffect(() => {
    if (!authorized) {
      return;
    }
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    void loadAuditSnapshot(controller.signal)
      .then((res) => {
        if (!res.skipped) {
          commitAuditSnapshot(controller.signal, { ok: true, data: res.res });
        }
      })
      .catch((err) => {
        commitAuditSnapshot(controller.signal, { ok: false, err });
      });

    return () => {
      controller.abort();
      verifyAbortRef.current?.abort();
    };
  }, [authorized, loadAuditSnapshot, commitAuditSnapshot]);

  function triggerReload() {
    if (!authorized) {
      return;
    }
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    void loadAuditSnapshot(controller.signal)
      .then((res) => {
        if (!res.skipped) {
          commitAuditSnapshot(controller.signal, { ok: true, data: res.res });
        }
      })
      .catch((err) => {
        commitAuditSnapshot(controller.signal, { ok: false, err });
      });
  }

  function handleFilterSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedCaseId = caseIdInput.trim();
    if (trimmedCaseId && !UUID_PATTERN.test(trimmedCaseId)) {
      setFilterValidationError(
        "Case ID filter requires a valid Case UUID (FastAPI GET /audit/logs accepts UUID case_id).",
      );
      return;
    }
    setFilterValidationError(null);
    setOffset(0);
    setLoading(true);
    setAppliedFilters({
      action: actionInput.trim() || undefined,
      case_id: trimmedCaseId || undefined,
      actor_id: actorIdInput.trim() || undefined,
    });
  }

  function handleClearFilters() {
    setActionInput("");
    setCaseIdInput("");
    setActorIdInput("");
    setFilterValidationError(null);
    setOffset(0);
    setLoading(true);
    setAppliedFilters({});
  }

  async function handleVerifyChain() {
    if (verifying) {
      return;
    }
    verifyAbortRef.current?.abort();
    const controller = new AbortController();
    verifyAbortRef.current = controller;
    setVerifying(true);
    setVerifyError(null);

    try {
      const result = await verifyAuditChain(controller.signal);
      if (!controller.signal.aborted) {
        setVerifyResult(result);
        setVerifiedAt(new Date().toISOString());
      }
    } catch (err) {
      if (controller.signal.aborted) {
        return;
      }
      if (err instanceof BackendApiError) {
        if (err.status === 403) {
          setForbiddenDetail(err.detail);
        }
        setVerifyError(`${err.detail} (HTTP ${err.status})`);
      } else {
        setVerifyError(err instanceof Error ? err.message : "Failed to verify audit hash chain.");
      }
    } finally {
      if (!controller.signal.aborted) {
        setVerifying(false);
      }
    }
  }

  if (!principal) {
    return null;
  }

  if (!authorized || forbiddenDetail) {
    return (
      <section
        aria-label="Global audit access denied"
        data-testid="audit-access-denied"
        className="mx-auto max-w-3xl rounded-lg border border-red-200 bg-red-50 p-6 text-sm text-red-900 shadow-sm"
      >
        <h1 className="text-lg font-semibold">Global Audit Explorer Restricted</h1>
        <p className="mt-2">
          {forbiddenDetail ??
            `Your role (${formatEnumLabel(principal.role)}) is not authorized to inspect global tenant audit logs or verify the hash chain. Only Ops Lead and Admin roles are permitted by FastAPI.`}
        </p>
      </section>
    );
  }

  const items = logPage?.items ?? [];
  const total = logPage?.total ?? 0;
  const currentPage = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));
  const chainConfirmedValid = Boolean(
    verifyResult && verifyResult.valid === true && verifyResult.errors.length === 0,
  );

  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Global Audit Explorer</h1>
          <p className="mt-1 text-sm text-slate-600">
            Read-only, hash-chained audit ledger for tenant{" "}
            <span className="font-mono font-medium text-slate-800">{principal.tenant_slug}</span>.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={triggerReload}
            disabled={loading}
            className="rounded-md border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            {loading ? "Refreshing..." : "Refresh Logs"}
          </button>
          <button
            type="button"
            onClick={() => void handleVerifyChain()}
            disabled={verifying}
            className="rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-60"
          >
            {verifying ? "Verifying Chain..." : "Verify Hash Chain"}
          </button>
        </div>
      </div>

      {/* Verification Status Panel */}
      {verifyError ? (
        <div
          role="alert"
          data-testid="audit-verify-error"
          className="rounded-lg border border-red-300 bg-red-50 p-4 text-xs text-red-900"
        >
          Verification request failed: {verifyError}
        </div>
      ) : null}

      {verifyResult ? (
        <section
          aria-label="Hash chain verification status"
          data-testid="audit-verify-result"
          className={`rounded-lg border p-4 text-xs shadow-sm ${
            chainConfirmedValid
              ? "border-emerald-300 bg-emerald-50 text-emerald-950"
              : "border-red-300 bg-red-50 text-red-950"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-semibold">
              {chainConfirmedValid
                ? "Hash-Chain Integrity Verified"
                : "Hash-Chain Integrity Failed"}
            </span>
            <span className="text-slate-700">
              Verified at {formatTimestamp(verifiedAt)}
            </span>
          </div>

          <div className="mt-2 flex flex-wrap gap-4">
            <span>
              Scope: <strong className="font-mono">{principal.tenant_slug}</strong> (
              {principal.tenant_id.slice(0, 8)}…)
            </span>
            <span>
              Entries checked: <strong>{verifyResult.checked_count}</strong>
            </span>
            <span>
              Errors reported: <strong>{verifyResult.errors.length}</strong>
            </span>
          </div>

          {verifyResult.errors.length > 0 ? (
            <div className="mt-3 space-y-1.5 rounded border border-red-200 bg-white p-3 text-red-900">
              <p className="font-semibold">
                First chain failure: {verifyResult.errors[0]}
              </p>
              {verifyResult.errors.length > 1 ? (
                <ul className="list-disc pl-4">
                  {verifyResult.errors.slice(1).map((errMsg, idx) => (
                    <li key={idx}>{errMsg}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
        </section>
      ) : null}

      {/* Filter Bar */}
      <form
        onSubmit={handleFilterSubmit}
        aria-label="Audit filters"
        className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
      >
        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          <div>
            <label htmlFor="audit-action" className="block text-xs font-medium text-slate-600">
              Action (exact match)
            </label>
            <input
              id="audit-action"
              type="text"
              value={actionInput}
              onChange={(e) => setActionInput(e.target.value)}
              placeholder="e.g. CASE_STATUS_UPDATED"
              className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="audit-case-id" className="block text-xs font-medium text-slate-600">
              Case UUID
            </label>
            <input
              id="audit-case-id"
              type="text"
              value={caseIdInput}
              onChange={(e) => setCaseIdInput(e.target.value)}
              placeholder="e.g. 33333333-3333-4333-..."
              className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 font-mono text-sm"
            />
          </div>

          <div>
            <label htmlFor="audit-actor-id" className="block text-xs font-medium text-slate-600">
              Actor ID (exact match)
            </label>
            <input
              id="audit-actor-id"
              type="text"
              value={actorIdInput}
              onChange={(e) => setActorIdInput(e.target.value)}
              placeholder="e.g. manager_1"
              className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>

          <div className="flex items-end gap-2">
            <button
              type="submit"
              className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
            >
              Apply Filters
            </button>
            <button
              type="button"
              onClick={handleClearFilters}
              className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Clear
            </button>
          </div>
        </div>

        {filterValidationError ? (
          <p role="alert" className="mt-2 text-xs text-red-700">
            {filterValidationError}
          </p>
        ) : null}
      </form>

      {error ? (
        <div
          role="alert"
          data-testid="audit-error-banner"
          className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800"
        >
          {error}
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Audit Table */}
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm lg:col-span-2">
          {loading && items.length === 0 ? (
            <div className="space-y-2 p-6" data-testid="audit-loading">
              <div className="h-5 w-40 animate-pulse rounded bg-slate-200" />
              <div className="h-10 w-full animate-pulse rounded bg-slate-100" />
              <div className="h-10 w-full animate-pulse rounded bg-slate-100" />
            </div>
          ) : items.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-500" data-testid="audit-empty">
              No audit events match the active filters.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 font-semibold uppercase tracking-wide text-slate-600">
                  <tr>
                    <th className="px-3 py-2.5">Seq</th>
                    <th className="px-3 py-2.5">Timestamp (UTC)</th>
                    <th className="px-3 py-2.5">Action</th>
                    <th className="px-3 py-2.5">Actor</th>
                    <th className="px-3 py-2.5">Target / Case</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 bg-white">
                  {items.map((ev) => {
                    const isSelected = selectedEvent?.id === ev.id;
                    return (
                      <tr
                        key={ev.id}
                        data-testid={`audit-row-${ev.id}`}
                        onClick={() => setSelectedEvent(ev)}
                        className={`cursor-pointer transition ${
                          isSelected ? "bg-amber-50/70" : "hover:bg-slate-50"
                        }`}
                      >
                        <td className="whitespace-nowrap px-3 py-2.5 font-mono text-slate-600">
                          {ev.sequence_number !== null ? `#${ev.sequence_number}` : "—"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-slate-600">
                          {formatTimestamp(ev.created_at)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 font-mono font-semibold text-slate-900">
                          {ev.action}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-slate-700">
                          {ev.actor_type}
                          {ev.actor_id ? ` · ${ev.actor_id}` : ""}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 font-mono text-slate-700">
                          {ev.case_id ? (
                            <Link
                              href={`/cases/${encodeURIComponent(ev.case_id)}`}
                              onClick={(e) => e.stopPropagation()}
                              className="text-amber-800 underline hover:text-amber-950"
                            >
                              {ev.target_id ?? `${ev.case_id.slice(0, 8)}…`}
                            </Link>
                          ) : (
                            <span>{ev.target_id ?? "—"}</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* Pagination Footer */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
            <span>
              Total: <strong>{total}</strong> events
            </span>
            <div className="flex items-center gap-3">
              <label className="flex items-center gap-1">
                <span>Limit:</span>
                <select
                  aria-label="Audit page size"
                  value={limit}
                  onChange={(e) => {
                    setLimit(Number(e.target.value));
                    setOffset(0);
                    setLoading(true);
                  }}
                  className="rounded border border-slate-300 bg-white px-2 py-1"
                >
                  <option value={25}>25</option>
                  <option value={50}>50</option>
                  <option value={100}>100</option>
                </select>
              </label>
              <button
                type="button"
                disabled={offset <= 0}
                onClick={() => {
                  setOffset(Math.max(0, offset - limit));
                  setLoading(true);
                }}
                className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium hover:bg-slate-100 disabled:opacity-50"
              >
                Previous
              </button>
              <span data-testid="audit-page-indicator">
                Page {currentPage} of {totalPages}
              </span>
              <button
                type="button"
                disabled={offset + items.length >= total}
                onClick={() => {
                  setOffset(offset + limit);
                  setLoading(true);
                }}
                className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium hover:bg-slate-100 disabled:opacity-50"
              >
                Next
              </button>
            </div>
          </div>
        </div>

        {/* Selected Record Inspector */}
        <aside
          aria-label="Audit record details"
          data-testid="audit-detail-panel"
          className="rounded-lg border border-slate-200 bg-white p-5 text-xs shadow-sm"
        >
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
            Audit Record Detail
          </h2>
          {!selectedEvent ? (
            <p className="mt-3 italic text-slate-500">
              Select an audit entry from the table to inspect full metadata and hash links.
            </p>
          ) : (
            <div className="mt-3 space-y-3">
              <div>
                <span className="block text-slate-500">Action</span>
                <span className="font-mono font-semibold text-slate-900">
                  {selectedEvent.action}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <span className="block text-slate-500">Sequence</span>
                  <span className="font-mono text-slate-900">
                    {selectedEvent.sequence_number ?? "—"}
                  </span>
                </div>
                <div>
                  <span className="block text-slate-500">Timestamp</span>
                  <span className="text-slate-900">{formatTimestamp(selectedEvent.created_at)}</span>
                </div>
              </div>
              <div>
                <span className="block text-slate-500">Actor</span>
                <span className="font-mono text-slate-900">
                  {selectedEvent.actor_type} ({selectedEvent.actor_id ?? "system"})
                </span>
              </div>
              <div>
                <span className="block text-slate-500">Record Hash</span>
                <span className="break-all font-mono text-[11px] text-slate-700">
                  {selectedEvent.record_hash ?? "None"}
                </span>
              </div>
              <div>
                <span className="block text-slate-500">Previous Hash</span>
                <span className="break-all font-mono text-[11px] text-slate-700">
                  {selectedEvent.prev_hash ?? "(genesis)"}
                </span>
              </div>
              <div>
                <span className="block text-slate-500">Sanitized Metadata</span>
                <pre className="mt-1 overflow-x-auto rounded border border-slate-200 bg-slate-50 p-2 font-mono text-[11px] text-slate-800">
                  {JSON.stringify(sanitizeAuditDetails(selectedEvent.details ?? {}), null, 2)}
                </pre>
              </div>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
