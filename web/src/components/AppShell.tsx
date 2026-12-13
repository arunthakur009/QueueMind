"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { fetchBackendHealth, logoutOperator } from "@/lib/client-api";
import { formatRoleLabel, getVisibleNavItems } from "@/lib/navigation";
import type { HealthResponse, OperatorPrincipal } from "@/lib/types";
import { OperatorProvider } from "./OperatorContext";

interface AppShellProps {
  principal: OperatorPrincipal;
  children: React.ReactNode;
}

export function AppShell({ principal, children }: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const navItems = getVisibleNavItems(principal.role);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthChecked, setHealthChecked] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  useEffect(() => {
    let active = true;
    fetchBackendHealth()
      .then((res) => {
        if (active) {
          setHealth(res);
          setHealthChecked(true);
        }
      })
      .catch(() => {
        if (active) {
          setHealth(null);
          setHealthChecked(true);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleLogout() {
    setLoggingOut(true);
    try {
      await logoutOperator();
    } finally {
      router.replace("/login");
      router.refresh();
    }
  }

  const backendHealthy = Boolean(health?.status === "ok" && health.database_connected);

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-slate-900 text-slate-100">
        <div className="border-b border-slate-800 px-5 py-4">
          <p className="text-xs font-semibold uppercase tracking-wider text-amber-400">
            QueueMind AI
          </p>
          <p className="mt-1 text-sm font-medium text-white">Operator Dashboard</p>
          <div className="mt-2 inline-flex items-center gap-1.5 rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
            <span className="text-slate-400">Tenant:</span>
            <span className="font-mono font-medium text-white">{principal.tenant_slug}</span>
          </div>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-4" aria-label="Dashboard navigation">
          {navItems.map((item) => {
            const active =
              item.href === "/" ? pathname === "/" : pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.id}
                href={item.href}
                className={`block rounded-md px-3 py-2 text-sm font-medium transition ${
                  active
                    ? "bg-amber-500/15 text-amber-300"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-slate-800 px-4 py-3 text-xs text-slate-400">
          Navigation visibility adapts to role as UX convenience; FastAPI enforces all RBAC server-side.
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-white px-6 py-3">
          <div className="flex items-center gap-3">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
                !healthChecked
                  ? "bg-slate-100 text-slate-600"
                  : backendHealthy
                    ? "bg-emerald-50 text-emerald-700"
                    : "bg-red-50 text-red-700"
              }`}
              data-testid="backend-health-indicator"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  !healthChecked ? "bg-slate-400" : backendHealthy ? "bg-emerald-500" : "bg-red-500"
                }`}
              />
              {!healthChecked
                ? "Checking backend..."
                : backendHealthy
                  ? "Backend Healthy"
                  : "Backend Degraded"}
            </span>
          </div>

          <div className="flex items-center gap-4">
            <div className="text-right">
              <p className="text-sm font-medium text-slate-900" data-testid="operator-display-name">
                {principal.display_name}
              </p>
              <p className="text-xs text-slate-500">
                @{principal.username} ·{" "}
                <span className="font-medium text-slate-700" data-testid="operator-role">
                  {formatRoleLabel(principal.role)}
                </span>
              </p>
            </div>

            <button
              type="button"
              onClick={handleLogout}
              disabled={loggingOut}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
            >
              {loggingOut ? "Signing out..." : "Logout"}
            </button>
          </div>
        </header>

        <main className="flex-1 p-6">
          <OperatorProvider principal={principal}>{children}</OperatorProvider>
        </main>
      </div>
    </div>
  );
}
