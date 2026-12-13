"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useOperatorPrincipal } from "@/components/OperatorContext";
import { formatTimestamp, USER_ROLE_OPTIONS } from "@/lib/badges";
import { BackendApiError, fetchTenantUsers, provisionUser } from "@/lib/client-api";
import { formatRoleLabel } from "@/lib/navigation";
import type { OperatorPrincipal, UserRead, UserRole } from "@/lib/types";

interface AdminOperatorManagerProps {
  principalOverride?: OperatorPrincipal;
}

const DEFAULT_LIMIT = 50;

export function AdminOperatorManager({ principalOverride }: AdminOperatorManagerProps) {
  const contextPrincipal = useOperatorPrincipal();
  const principal = principalOverride ?? contextPrincipal;
  const isAdmin = principal?.role === "admin";

  const [roleFilter, setRoleFilter] = useState<UserRole | "">("");
  const [activeFilter, setActiveFilter] = useState<"" | "true" | "false">("");
  const [pageSearch, setPageSearch] = useState("");
  const [offset, setOffset] = useState(0);

  const [users, setUsers] = useState<UserRead[]>([]);
  const [loading, setLoading] = useState(Boolean(isAdmin));
  const [directoryError, setDirectoryError] = useState<string | null>(null);
  const [forbiddenDetail, setForbiddenDetail] = useState<string | null>(null);

  // Provisioning form state
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("support_agent");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitSuccess, setSubmitSuccess] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const loadDirectorySnapshot = useCallback(
    async (signal: AbortSignal) => {
      if (!isAdmin) {
        return { skipped: true as const };
      }
      const list = await fetchTenantUsers(
        {
          role: roleFilter || undefined,
          isActive: activeFilter === "" ? undefined : activeFilter === "true",
          limit: DEFAULT_LIMIT,
          offset,
        },
        signal,
      );
      return { skipped: false as const, list };
    },
    [isAdmin, roleFilter, activeFilter, offset],
  );

  const commitDirectorySnapshot = useCallback(
    (
      signal: AbortSignal,
      outcome: { ok: true; data: UserRead[] } | { ok: false; err: unknown },
    ) => {
      if (signal.aborted) {
        return;
      }
      if (outcome.ok) {
        setUsers(outcome.data);
        setDirectoryError(null);
        setForbiddenDetail(null);
      } else {
        const err = outcome.err;
        if (err instanceof BackendApiError) {
          if (err.status === 403) {
            setForbiddenDetail(err.detail);
          } else {
            setDirectoryError(`${err.detail} (HTTP ${err.status})`);
          }
        } else {
          setDirectoryError(err instanceof Error ? err.message : "Failed to load tenant users.");
        }
      }
      setLoading(false);
    },
    [],
  );

  useEffect(() => {
    if (!isAdmin) {
      return;
    }
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    void loadDirectorySnapshot(controller.signal)
      .then((res) => {
        if (!res.skipped) {
          commitDirectorySnapshot(controller.signal, { ok: true, data: res.list });
        }
      })
      .catch((err) => {
        commitDirectorySnapshot(controller.signal, { ok: false, err });
      });

    return () => {
      controller.abort();
    };
  }, [isAdmin, loadDirectorySnapshot, commitDirectorySnapshot]);

  function reloadDirectory() {
    if (!isAdmin) {
      return;
    }
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setDirectoryError(null);

    void loadDirectorySnapshot(controller.signal)
      .then((res) => {
        if (!res.skipped) {
          commitDirectorySnapshot(controller.signal, { ok: true, data: res.list });
        }
      })
      .catch((err) => {
        commitDirectorySnapshot(controller.signal, { ok: false, err });
      });
  }

  function validateProvisionForm(): Record<string, string> {
    const errors: Record<string, string> = {};
    const trimmedUser = username.trim();
    const trimmedDisplay = displayName.trim();
    if (trimmedUser.length < 2 || trimmedUser.length > 128) {
      errors.username = "Username must be between 2 and 128 characters.";
    }
    if (trimmedDisplay.length < 1 || trimmedDisplay.length > 255) {
      errors.displayName = "Display name is required (max 255 characters).";
    }
    if (password.length < 8 || password.length > 256) {
      errors.password = "Password must be between 8 and 256 characters.";
    }
    return errors;
  }

  async function handleProvisionSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) {
      return;
    }
    setSubmitError(null);
    setSubmitSuccess(null);

    const validation = validateProvisionForm();
    if (Object.keys(validation).length > 0) {
      setFieldErrors(validation);
      return;
    }
    setFieldErrors({});
    setSubmitting(true);

    try {
      const created = await provisionUser({
        username: username.trim(),
        display_name: displayName.trim(),
        password,
        role,
      });
      // Immediately clear password field on success
      setPassword("");
      setUsername("");
      setDisplayName("");
      setRole("support_agent");
      setSubmitSuccess(
        `Provisioned operator @${created.username} (${formatRoleLabel(created.role)}) in tenant.`,
      );
      reloadDirectory();
    } catch (err) {
      if (err instanceof BackendApiError) {
        if (err.status === 403) {
          setForbiddenDetail(err.detail);
          setSubmitError(`Permission denied (403): ${err.detail}`);
        } else if (err.status === 409) {
          setSubmitError(`Duplicate operator (409): ${err.detail}`);
        } else {
          setSubmitError(`${err.detail} (HTTP ${err.status})`);
        }
      } else {
        setSubmitError(err instanceof Error ? err.message : "Failed to provision operator.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  const visibleUsers = useMemo(() => {
    const query = pageSearch.trim().toLowerCase();
    if (!query) {
      return users;
    }
    return users.filter(
      (u) =>
        u.username.toLowerCase().includes(query) ||
        u.display_name.toLowerCase().includes(query),
    );
  }, [users, pageSearch]);

  if (!principal) {
    return null;
  }

  if (!isAdmin || forbiddenDetail) {
    return (
      <section
        aria-label="Admin access denied"
        data-testid="admin-access-denied"
        className="mx-auto max-w-3xl rounded-lg border border-red-200 bg-red-50 p-6 text-sm text-red-900 shadow-sm"
      >
        <h1 className="text-lg font-semibold">Admin Operator Management Restricted</h1>
        <p className="mt-2">
          {forbiddenDetail ??
            `Your role (${formatRoleLabel(principal.role)}) is not permitted to manage or provision tenant operators. Only Admin principals are authorized by FastAPI.`}
        </p>
      </section>
    );
  }

  const currentPage = Math.floor(offset / DEFAULT_LIMIT) + 1;
  const hasNextPage = users.length === DEFAULT_LIMIT;

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Admin Operator Management</h1>
          <p className="mt-1 text-sm text-slate-600">
            Tenant-scoped directory and provisioning for{" "}
            <span className="font-mono font-medium text-slate-800">{principal.tenant_slug}</span>.
          </p>
        </div>

        <button
          type="button"
          onClick={reloadDirectory}
          disabled={loading}
          className="rounded-md border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
        >
          {loading ? "Refreshing..." : "Refresh Directory"}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Operator Directory */}
        <section
          aria-label="Tenant operator directory"
          className="space-y-4 lg:col-span-2"
        >
          <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm sm:grid-cols-3">
            <div>
              <label htmlFor="admin-role-filter" className="block text-xs font-medium text-slate-600">
                Role (server filter)
              </label>
              <select
                id="admin-role-filter"
                value={roleFilter}
                onChange={(e) => {
                  setRoleFilter(e.target.value as UserRole | "");
                  setOffset(0);
                  setLoading(true);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="">All roles</option>
                {USER_ROLE_OPTIONS.map((r) => (
                  <option key={r} value={r}>
                    {formatRoleLabel(r)}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="admin-active-filter" className="block text-xs font-medium text-slate-600">
                Active Status (server filter)
              </label>
              <select
                id="admin-active-filter"
                value={activeFilter}
                onChange={(e) => {
                  setActiveFilter(e.target.value as "" | "true" | "false");
                  setOffset(0);
                  setLoading(true);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="">All accounts</option>
                <option value="true">Active only</option>
                <option value="false">Inactive only</option>
              </select>
            </div>

            <div>
              <label htmlFor="admin-page-search" className="block text-xs font-medium text-slate-600">
                Filter loaded page
              </label>
              <input
                id="admin-page-search"
                type="search"
                value={pageSearch}
                onChange={(e) => setPageSearch(e.target.value)}
                placeholder="Username or display name..."
                className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>

          {directoryError ? (
            <div
              role="alert"
              data-testid="admin-directory-error"
              className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-xs text-red-800"
            >
              {directoryError}
            </div>
          ) : null}

          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
            {loading && users.length === 0 ? (
              <div className="space-y-2 p-6" data-testid="admin-loading">
                <div className="h-5 w-40 animate-pulse rounded bg-slate-200" />
                <div className="h-10 w-full animate-pulse rounded bg-slate-100" />
              </div>
            ) : visibleUsers.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-500" data-testid="admin-empty">
                No tenant operators found for the selected criteria.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table
                  aria-label="Operators table"
                  data-testid="admin-users-table"
                  className="min-w-full divide-y divide-slate-200 text-left text-xs"
                >
                  <thead className="bg-slate-50 font-semibold uppercase tracking-wide text-slate-600">
                    <tr>
                      <th className="px-4 py-3">Username</th>
                      <th className="px-4 py-3">Display Name</th>
                      <th className="px-4 py-3">Role</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Created (UTC)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 bg-white">
                    {visibleUsers.map((u) => (
                      <tr key={u.id} data-testid={`user-row-${u.username}`}>
                        <td className="whitespace-nowrap px-4 py-3 font-mono font-semibold text-slate-900">
                          @{u.username}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-slate-800">
                          {u.display_name}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                          {formatRoleLabel(u.role)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3">
                          <span
                            className={`inline-flex rounded px-2 py-0.5 text-[11px] font-medium ${
                              u.is_active
                                ? "border border-emerald-200 bg-emerald-50 text-emerald-800"
                                : "border border-slate-200 bg-slate-100 text-slate-600"
                            }`}
                          >
                            {u.is_active ? "Active" : "Inactive"}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-slate-500">
                          {formatTimestamp(u.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
              <span>Showing {visibleUsers.length} operators (page {currentPage})</span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={offset <= 0}
                  onClick={() => {
                    setOffset(Math.max(0, offset - DEFAULT_LIMIT));
                    setLoading(true);
                  }}
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium hover:bg-slate-100 disabled:opacity-50"
                >
                  Previous
                </button>
                <button
                  type="button"
                  disabled={!hasNextPage}
                  onClick={() => {
                    setOffset(offset + DEFAULT_LIMIT);
                    setLoading(true);
                  }}
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium hover:bg-slate-100 disabled:opacity-50"
                >
                  Next
                </button>
              </div>
            </div>
          </div>
        </section>

        {/* Provisioning Form */}
        <section
          aria-label="Provision new operator"
          className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
        >
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
            Provision New Operator
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            Creates an operator in tenant <span className="font-mono">{principal.tenant_slug}</span>.
            Passwords are hashed server-side and never returned.
          </p>

          {submitError ? (
            <div
              role="alert"
              data-testid="provision-error"
              className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
            >
              {submitError}
            </div>
          ) : null}

          {submitSuccess ? (
            <div
              role="status"
              data-testid="provision-success"
              className="mt-3 rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
            >
              {submitSuccess}
            </div>
          ) : null}

          <form onSubmit={handleProvisionSubmit} className="mt-4 space-y-3" noValidate>
            <div>
              <label htmlFor="provision-username" className="block text-xs font-medium text-slate-700">
                Username
              </label>
              <input
                id="provision-username"
                name="username"
                type="text"
                autoComplete="off"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                disabled={submitting}
                placeholder="e.g. manager_priya"
                className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
              {fieldErrors.username ? (
                <p role="alert" className="mt-1 text-xs text-red-700">
                  {fieldErrors.username}
                </p>
              ) : null}
            </div>

            <div>
              <label htmlFor="provision-display-name" className="block text-xs font-medium text-slate-700">
                Display Name
              </label>
              <input
                id="provision-display-name"
                name="display_name"
                type="text"
                autoComplete="off"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                disabled={submitting}
                placeholder="e.g. Priya Sharma"
                className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
              {fieldErrors.displayName ? (
                <p role="alert" className="mt-1 text-xs text-red-700">
                  {fieldErrors.displayName}
                </p>
              ) : null}
            </div>

            <div>
              <label htmlFor="provision-password" className="block text-xs font-medium text-slate-700">
                Initial Password
              </label>
              <input
                id="provision-password"
                name="password"
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={submitting}
                placeholder="Minimum 8 characters"
                className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
              {fieldErrors.password ? (
                <p role="alert" className="mt-1 text-xs text-red-700">
                  {fieldErrors.password}
                </p>
              ) : null}
            </div>

            <div>
              <label htmlFor="provision-role" className="block text-xs font-medium text-slate-700">
                Role
              </label>
              <select
                id="provision-role"
                name="role"
                value={role}
                onChange={(e) => setRole(e.target.value as UserRole)}
                disabled={submitting}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                {USER_ROLE_OPTIONS.map((r) => (
                  <option key={r} value={r}>
                    {formatRoleLabel(r)} ({r})
                  </option>
                ))}
              </select>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-60"
            >
              {submitting ? "Provisioning..." : "Provision Operator"}
            </button>
          </form>
        </section>
      </div>
    </div>
  );
}
