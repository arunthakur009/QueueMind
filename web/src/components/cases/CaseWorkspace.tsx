"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useOperatorPrincipal } from "@/components/OperatorContext";
import { canOperateApprovals } from "@/lib/badges";
import {
  BackendApiError,
  fetchCaseAudit,
  fetchCaseDetails,
  fetchCaseDrafts,
  fetchCaseExecutions,
  fetchCaseVerification,
  fetchTenantUsers,
} from "@/lib/client-api";
import type {
  AuditLogDetailRead,
  CaseDetailResponse,
  ExternalActionExecutionRead,
  OperatorPrincipal,
  ResponseDraftRead,
  UserRead,
  VerificationFindingResponse,
} from "@/lib/types";
import { ApprovalPanel } from "./ApprovalPanel";
import { AssignmentPanel } from "./AssignmentPanel";
import { CaseAuditTimeline } from "./CaseAuditTimeline";
import { CaseHeader } from "./CaseHeader";
import { CaseOverview } from "./CaseOverview";
import { CaseStatusControl } from "./CaseStatusControl";
import { CaseWorkspaceSkeleton } from "./CaseWorkspaceSkeleton";
import { ConversationTimeline } from "./ConversationTimeline";
import { CustomerPanel } from "./CustomerPanel";
import { ResponseDraftWorkspace } from "./ResponseDraftWorkspace";
import { RiskAssessmentPanel } from "./RiskAssessmentPanel";

interface CaseWorkspaceProps {
  caseRef: string;
  principalOverride?: OperatorPrincipal;
}

function buildSafeQueueBackHref(rawFrom: string | null): string {
  if (!rawFrom || !rawFrom.trim()) {
    return "/";
  }
  try {
    const clean = new URLSearchParams(rawFrom.startsWith("?") ? rawFrom.slice(1) : rawFrom);
    const qs = clean.toString();
    return qs ? `/?${qs}` : "/";
  } catch {
    return "/";
  }
}

export function CaseWorkspace({ caseRef, principalOverride }: CaseWorkspaceProps) {
  const searchParams = useSearchParams();
  const contextPrincipal = useOperatorPrincipal();
  const principal = principalOverride ?? contextPrincipal;

  const backHref = useMemo(
    () => buildSafeQueueBackHref(searchParams.get("from")),
    [searchParams],
  );

  const [detail, setDetail] = useState<CaseDetailResponse | null>(null);
  const [executions, setExecutions] = useState<ExternalActionExecutionRead[]>([]);
  const [executionsError, setExecutionsError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<ResponseDraftRead[]>([]);
  const [draftsError, setDraftsError] = useState<string | null>(null);
  const [verifications, setVerifications] = useState<VerificationFindingResponse[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditLogDetailRead[]>([]);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [users, setUsers] = useState<UserRead[]>([]);
  const [usersError, setUsersError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const applyWorkspaceSnapshot = useCallback(
    async (signal: AbortSignal) => {
      const canLoadDirectory = principal ? canOperateApprovals(principal.role) : false;

      const [detailRes, execRes, auditRes, draftsRes, verifRes, usersRes] =
        await Promise.allSettled([
          fetchCaseDetails(caseRef, signal),
          fetchCaseExecutions(caseRef, signal),
          fetchCaseAudit(caseRef, signal),
          fetchCaseDrafts(caseRef, signal),
          Promise.allSettled([
            fetchCaseVerification(caseRef, "order", signal),
            fetchCaseVerification(caseRef, "refund", signal),
            fetchCaseVerification(caseRef, "installation", signal),
            fetchCaseVerification(caseRef, "service_history", signal),
          ]),
          canLoadDirectory
            ? fetchTenantUsers({ isActive: true, limit: 200 }, signal)
            : Promise.resolve<UserRead[]>([]),
        ]);

      return { detailRes, execRes, auditRes, draftsRes, verifRes, usersRes };
    },
    [caseRef, principal],
  );

  const commitWorkspaceSnapshot = useCallback(
    (
      signal: AbortSignal,
      snapshot: Awaited<ReturnType<typeof applyWorkspaceSnapshot>>,
    ) => {
      if (signal.aborted) {
        return;
      }
      const { detailRes, execRes, auditRes, draftsRes, verifRes, usersRes } = snapshot;

      if (detailRes.status === "fulfilled") {
        setDetail(detailRes.value);
        setError(null);
      } else {
        const reason = detailRes.reason;
        setError(
          reason instanceof BackendApiError
            ? `${reason.detail} (HTTP ${reason.status})`
            : reason instanceof Error
              ? reason.message
              : "Failed to load case workspace.",
        );
      }

      if (execRes.status === "fulfilled") {
        setExecutions(execRes.value);
        setExecutionsError(null);
      } else {
        const reason = execRes.reason;
        setExecutionsError(
          reason instanceof BackendApiError ? reason.detail : "Unable to load executions",
        );
      }

      if (auditRes.status === "fulfilled") {
        setAuditEvents(auditRes.value);
        setAuditError(null);
      } else {
        const reason = auditRes.reason;
        setAuditError(
          reason instanceof BackendApiError ? reason.detail : "Unable to load audit timeline",
        );
      }

      if (draftsRes.status === "fulfilled") {
        setDrafts(draftsRes.value);
        setDraftsError(null);
      } else {
        setDrafts([]);
        const reason = draftsRes.reason;
        setDraftsError(
          reason instanceof BackendApiError && reason.status === 404
            ? null
            : reason instanceof BackendApiError
              ? reason.detail
              : "Unable to load response drafts",
        );
      }

      if (verifRes.status === "fulfilled") {
        const collected: VerificationFindingResponse[] = [];
        for (const item of verifRes.value) {
          if (item.status === "fulfilled") {
            collected.push(item.value);
          }
        }
        setVerifications(collected);
      } else {
        setVerifications([]);
      }

      if (usersRes.status === "fulfilled") {
        setUsers(usersRes.value);
        setUsersError(null);
      } else {
        const reason = usersRes.reason;
        setUsersError(
          reason instanceof BackendApiError ? reason.detail : "Unable to load operator directory",
        );
      }

      setLoading(false);
      setRefreshing(false);
    },
    [],
  );

  useEffect(() => {
    const controller = new AbortController();
    abortRef.current = controller;
    void applyWorkspaceSnapshot(controller.signal).then((snapshot) =>
      commitWorkspaceSnapshot(controller.signal, snapshot),
    );
    return () => {
      controller.abort();
    };
  }, [applyWorkspaceSnapshot, commitWorkspaceSnapshot]);

  const handleRefresh = useCallback(async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setRefreshing(true);
    setError(null);
    const snapshot = await applyWorkspaceSnapshot(controller.signal);
    commitWorkspaceSnapshot(controller.signal, snapshot);
  }, [applyWorkspaceSnapshot, commitWorkspaceSnapshot]);

  if (loading && !detail) {
    return <CaseWorkspaceSkeleton />;
  }

  if (error && !detail) {
    return (
      <div className="mx-auto max-w-3xl space-y-4">
        <Link
          href={backHref}
          className="inline-flex items-center gap-1 text-xs font-medium text-slate-600 hover:text-slate-900"
        >
          ← Back to Queue
        </Link>
        <div
          role="alert"
          data-testid="case-workspace-error"
          className="rounded-lg border border-red-300 bg-red-50 p-6 text-sm text-red-900"
        >
          <p className="font-semibold">Unable to load case {caseRef}</p>
          <p className="mt-1">{error}</p>
          <button
            type="button"
            onClick={() => void handleRefresh()}
            className="mt-4 rounded border border-red-300 bg-white px-3 py-1.5 text-xs font-medium text-red-800 hover:bg-red-100"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!detail || !principal) {
    return null;
  }

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <CaseHeader
        caseData={detail.case}
        backHref={backHref}
        refreshing={refreshing}
        onRefresh={() => void handleRefresh()}
      />

      {error ? (
        <div
          role="alert"
          className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-xs text-red-800"
        >
          Refresh warning: {error}
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <CaseOverview caseData={detail.case} messageCount={detail.messages.length} />
          <ConversationTimeline messages={detail.messages} />
          <ResponseDraftWorkspace
            caseData={detail.case}
            drafts={drafts}
            draftsError={draftsError}
            verifications={verifications}
            operatorUsername={principal.username}
            operatorRole={principal.role}
            onUpdated={handleRefresh}
          />
          <RiskAssessmentPanel
            caseData={detail.case}
            assessments={detail.assessments}
            onAssessed={handleRefresh}
          />
          <ApprovalPanel
            approvals={detail.approvals}
            executions={executions}
            executionsError={executionsError}
            operatorUsername={principal.username}
            operatorRole={principal.role}
            onUpdated={handleRefresh}
          />
          <CaseAuditTimeline events={auditEvents} error={auditError} />
        </div>

        <div className="space-y-6">
          <CustomerPanel customer={detail.customer} />
          <AssignmentPanel
            key={`${detail.case.assigned_team ?? ""}:${detail.case.assigned_agent ?? ""}`}
            caseData={detail.case}
            operatorRole={principal.role}
            users={users}
            usersError={usersError}
            onAssigned={handleRefresh}
          />
          <CaseStatusControl
            key={detail.case.status}
            caseData={detail.case}
            operatorRole={principal.role}
            onStatusUpdated={handleRefresh}
          />
        </div>
      </div>
    </div>
  );
}
