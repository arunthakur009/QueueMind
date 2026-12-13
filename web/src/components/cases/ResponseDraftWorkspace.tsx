"use client";

import { useMemo, useState } from "react";
import { useEveAgent } from "eve/react";
import {
  canOperateApprovals,
  formatChannelLabel,
  formatEnumLabel,
  formatTimestamp,
} from "@/lib/badges";
import {
  BackendApiError,
  CSRF_HEADER_NAME,
  decideCaseDraft,
  deliverCaseDraft,
  editCaseDraft,
  generateCorrelationId,
  readCsrfTokenFromDocument,
  submitDraftForApproval,
} from "@/lib/client-api";
import type {
  CaseRead,
  DraftStatus,
  EvidenceProvenance,
  ResponseDraftRead,
  UserRole,
  VerificationFindingResponse,
  VerificationStatus,
} from "@/lib/types";

interface ResponseDraftWorkspaceProps {
  caseData: CaseRead;
  drafts: readonly ResponseDraftRead[];
  draftsError: string | null;
  verifications: readonly VerificationFindingResponse[];
  operatorUsername: string;
  operatorRole: UserRole;
  onUpdated: () => Promise<void>;
}

function buildEveHeaders(): Record<string, string> {
  const headers: Record<string, string> = {
    "X-Correlation-ID": generateCorrelationId(),
  };
  const csrf = readCsrfTokenFromDocument();
  if (csrf) {
    headers[CSRF_HEADER_NAME] = csrf;
  }
  return headers;
}

function getDraftStatusBadgeClass(status: DraftStatus): string {
  switch (status) {
    case "APPROVED":
    case "READY_FOR_DELIVERY":
      return "border-emerald-300 bg-emerald-50 text-emerald-800";
    case "SENT":
      return "border-blue-300 bg-blue-50 text-blue-800";
    case "PENDING_APPROVAL":
    case "NEEDS_REVIEW":
    case "EDITED":
      return "border-amber-300 bg-amber-50 text-amber-800";
    case "DELIVERY_FAILED":
    case "REJECTED":
      return "border-red-300 bg-red-50 text-red-800";
    case "SUPERSEDED":
      return "border-slate-300 bg-slate-100 text-slate-600";
    default:
      return "border-slate-200 bg-slate-50 text-slate-700";
  }
}

function getVerificationBadgeClass(status: VerificationStatus): string {
  switch (status) {
    case "verified":
      return "border-emerald-300 bg-emerald-50 text-emerald-800";
    case "contradicted":
      return "border-red-300 bg-red-50 text-red-800";
    case "unverified":
      return "border-amber-300 bg-amber-50 text-amber-800";
    case "unavailable":
      return "border-slate-300 bg-slate-100 text-slate-600";
  }
}

function getProvenanceBadge(provenance: EvidenceProvenance): { label: string; cls: string } {
  switch (provenance) {
    case "verified_company_record":
      return {
        label: "Verified Company Record",
        cls: "border-emerald-200 bg-emerald-50 text-emerald-800",
      };
    case "customer_reported":
      return {
        label: "Customer Reported",
        cls: "border-sky-200 bg-sky-50 text-sky-800",
      };
    case "unverified_external_claim":
      return {
        label: "Unverified External Claim",
        cls: "border-amber-200 bg-amber-50 text-amber-800",
      };
    case "ai_inference":
      return {
        label: "AI Inference",
        cls: "border-purple-200 bg-purple-50 text-purple-800",
      };
    case "missing_information":
      return {
        label: "Missing Information",
        cls: "border-red-200 bg-red-50 text-red-800",
      };
  }
}

export function ResponseDraftWorkspace({
  caseData,
  drafts,
  draftsError,
  verifications,
  operatorUsername,
  operatorRole,
  onUpdated,
}: ResponseDraftWorkspaceProps) {
  const [selectedDraftId, setSelectedDraftId] = useState<string | null>(
    drafts[0]?.draft_id ?? null,
  );
  const activeDraft = useMemo(
    () => drafts.find((d) => d.draft_id === selectedDraftId) ?? drafts[0] ?? null,
    [drafts, selectedDraftId],
  );

  const [draftEditOverride, setDraftEditOverride] = useState<{
    key: string;
    text: string;
  } | null>(null);
  const [editNote, setEditNote] = useState<string>("");
  const [decisionComment, setDecisionComment] = useState<string>("");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  const activeDraftKey = activeDraft ? `${activeDraft.draft_id}:${activeDraft.updated_at}` : "";
  const editText =
    draftEditOverride !== null && draftEditOverride.key === activeDraftKey
      ? draftEditOverride.text
      : (activeDraft?.response_text ?? "");

  const eveAgent = useEveAgent({
    baseUrl: "/api",
    headers: buildEveHeaders,
  });

  const canApprove = canOperateApprovals(operatorRole);
  const textModifiedLocally =
    activeDraft !== null && editText.trim() !== activeDraft.response_text.trim();
  const isEditable =
    activeDraft !== null &&
    !activeDraft.stale &&
    !["SENT", "SUPERSEDED", "REJECTED"].includes(activeDraft.status);
  const isDecidable =
    activeDraft !== null &&
    !activeDraft.stale &&
    ["NEEDS_REVIEW", "PENDING_APPROVAL", "EDITED"].includes(activeDraft.status);
  const isCreatorSelf =
    activeDraft !== null &&
    activeDraft.requires_approval &&
    activeDraft.created_by === operatorUsername;
  const canDeliver =
    activeDraft !== null &&
    !activeDraft.stale &&
    !textModifiedLocally &&
    ["APPROVED", "READY_FOR_DELIVERY", "DELIVERY_FAILED"].includes(activeDraft.status) &&
    activeDraft.approved_text !== null &&
    activeDraft.approved_text === activeDraft.response_text &&
    (!activeDraft.requires_approval || canApprove);

  async function handleGenerateViaEve() {
    setBusyAction("eve");
    setActionError(null);
    setActionSuccess(null);
    try {
      await eveAgent.send(
        `Draft a customer response for ${caseData.case_reference} grounded in case verification evidence.`,
      );
      await onUpdated();
      setActionSuccess("Eve drafting turn completed; draft list refreshed.");
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to generate draft via Eve.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleSaveEdit() {
    if (!activeDraft || !editText.trim()) return;
    setBusyAction("edit");
    setActionError(null);
    setActionSuccess(null);
    try {
      const updated = await editCaseDraft(caseData.case_reference, activeDraft.draft_id, {
        response_text: editText.trim(),
        edit_note: editNote.trim() || null,
      });
      setSelectedDraftId(updated.draft_id);
      await onUpdated();
      setActionSuccess("Draft edit saved and revalidated. Re-approval is required before delivery.");
    } catch (err) {
      setActionError(
        err instanceof BackendApiError ? `${err.detail} (HTTP ${err.status})` : "Failed to save draft edit.",
      );
    } finally {
      setBusyAction(null);
    }
  }

  async function handleSubmitApproval() {
    if (!activeDraft) return;
    setBusyAction("submit");
    setActionError(null);
    setActionSuccess(null);
    try {
      const updated = await submitDraftForApproval(caseData.case_reference, activeDraft.draft_id);
      setSelectedDraftId(updated.draft_id);
      await onUpdated();
      setActionSuccess("Draft submitted to approval workflow.");
    } catch (err) {
      setActionError(
        err instanceof BackendApiError
          ? `${err.detail} (HTTP ${err.status})`
          : "Failed to submit draft for approval.",
      );
    } finally {
      setBusyAction(null);
    }
  }

  async function handleDecision(decision: "APPROVED" | "REJECTED") {
    if (!activeDraft) return;
    setBusyAction(decision);
    setActionError(null);
    setActionSuccess(null);
    try {
      const updated = await decideCaseDraft(caseData.case_reference, activeDraft.draft_id, {
        decision,
        comment: decisionComment.trim() || null,
      });
      setSelectedDraftId(updated.draft_id);
      await onUpdated();
      setActionSuccess(
        decision === "APPROVED"
          ? "Draft approved and frozen for simulated delivery."
          : "Draft rejected.",
      );
    } catch (err) {
      setActionError(
        err instanceof BackendApiError ? `${err.detail} (HTTP ${err.status})` : "Failed to record decision.",
      );
    } finally {
      setBusyAction(null);
    }
  }

  async function handleDeliver() {
    if (!activeDraft) return;
    setBusyAction("deliver");
    setActionError(null);
    setActionSuccess(null);
    try {
      const attempt = await deliverCaseDraft(
        caseData.case_reference,
        activeDraft.draft_id,
        `draft-deliver-${activeDraft.draft_id}-${Date.now()}`,
      );
      await onUpdated();
      setActionSuccess(
        `Simulated delivery recorded (${attempt.status}: ${attempt.external_reference ?? attempt.id}). No real external message was transmitted.`,
      );
    } catch (err) {
      setActionError(
        err instanceof BackendApiError ? `${err.detail} (HTTP ${err.status})` : "Simulated delivery failed.",
      );
    } finally {
      setBusyAction(null);
    }
  }

  return (
    <section
      aria-labelledby="response-draft-heading"
      data-testid="response-draft-workspace"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="response-draft-heading" className="text-sm font-semibold text-slate-900">
            Response Drafting &amp; Resolution Workspace
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Evidence-grounded drafts with deterministic policy validation, human approval, and mock-only delivery simulation.
          </p>
        </div>
        <button
          type="button"
          data-testid="draft-via-eve-button"
          onClick={() => void handleGenerateViaEve()}
          disabled={busyAction !== null}
          className="rounded border border-slate-300 bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busyAction === "eve"
            ? "Generating via Eve..."
            : activeDraft
              ? "Regenerate Draft via Eve"
              : "Generate Draft via Eve"}
        </button>
      </div>

      {/* Verification Evidence Summary */}
      {verifications.length > 0 ? (
        <div className="mt-4 rounded-md border border-slate-200 bg-slate-50 p-3" data-testid="verification-evidence-panel">
          <div className="mb-2 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
              Company Record Verification (Read-Only)
            </h3>
            <span className="text-[11px] text-slate-500">
              Distinguishes mock/internal records from customer claims
            </span>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {verifications.map((vf) => (
              <div
                key={vf.verification_type}
                data-testid={`verification-card-${vf.verification_type}`}
                className="rounded border border-slate-200 bg-white p-2.5 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <span className="font-semibold text-slate-800">
                    {formatEnumLabel(vf.verification_type)}
                  </span>
                  <div className="flex items-center gap-1">
                    <span
                      className={`inline-flex rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${getVerificationBadgeClass(vf.status)}`}
                    >
                      {vf.status}
                    </span>
                    <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] text-slate-600">
                      {vf.is_mock_source ? "Mock Source" : vf.source_mode}
                    </span>
                  </div>
                </div>
                <p className="mt-1 text-slate-700">{vf.evidence_summary}</p>
                {vf.missing_information.length > 0 ? (
                  <p className="mt-1 text-[11px] text-amber-800">
                    Missing: {vf.missing_information.join(", ")}
                  </p>
                ) : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {draftsError ? (
        <p className="mt-3 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          Response drafts unavailable: {draftsError}
        </p>
      ) : null}

      {actionError ? (
        <div
          role="alert"
          data-testid="draft-action-error"
          className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
        >
          {actionError}
        </div>
      ) : null}

      {actionSuccess ? (
        <div
          role="status"
          data-testid="draft-action-success"
          className="mt-3 rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
        >
          {actionSuccess}
        </div>
      ) : null}

      {drafts.length === 0 ? (
        <p className="mt-4 text-xs text-slate-500" data-testid="no-drafts-empty">
          No customer response drafts generated for this case yet. Use &ldquo;Generate Draft via Eve&rdquo; or the Eve Assistant to create an evidence-grounded draft.
        </p>
      ) : activeDraft ? (
        <div className="mt-4 space-y-4">
          {/* Draft Version Selector */}
          {drafts.length > 1 ? (
            <div className="flex flex-wrap items-center gap-2" data-testid="draft-history-tabs">
              <span className="text-[11px] font-medium text-slate-500">Draft versions:</span>
              {drafts.map((d) => (
                <button
                  key={d.draft_id}
                  type="button"
                  onClick={() => setSelectedDraftId(d.draft_id)}
                  className={`rounded border px-2 py-1 text-[11px] font-medium ${
                    d.draft_id === activeDraft.draft_id
                      ? "border-slate-900 bg-slate-900 text-white"
                      : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  v{d.version} · {formatEnumLabel(d.status)}
                  {d.stale ? " (Stale)" : ""}
                </button>
              ))}
            </div>
          ) : null}

          {/* Stale / Intent Shift Banner */}
          {activeDraft.stale || activeDraft.status === "SUPERSEDED" ? (
            <div
              role="alert"
              data-testid="draft-stale-banner"
              className="rounded-md border border-red-300 bg-red-50 p-3 text-xs text-red-900"
            >
              <span className="font-semibold">Stale / Superseded Draft:</span>{" "}
              {activeDraft.stale_reason ??
                "New customer messages or intent changes arrived after this draft was created. Generate a new draft before approving."}
            </div>
          ) : null}

          {/* Header Metadata */}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              data-testid="draft-status-badge"
              className={`inline-flex rounded border px-2 py-0.5 font-semibold ${getDraftStatusBadgeClass(activeDraft.status)}`}
            >
              v{activeDraft.version} · {formatEnumLabel(activeDraft.status)}
            </span>
            <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-slate-700">
              {formatEnumLabel(activeDraft.response_type)}
            </span>
            <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-slate-700">
              Channel: {formatChannelLabel(activeDraft.channel)}
            </span>
            <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-slate-700">
              Language: {activeDraft.language}
            </span>
            <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-slate-700">
              Sentiment: {formatEnumLabel(activeDraft.customer_sentiment)}
            </span>
            {activeDraft.safety_escalation ? (
              <span className="rounded border border-red-300 bg-red-100 px-2 py-0.5 font-semibold text-red-900">
                Safety Escalation Locked
              </span>
            ) : null}
          </div>

          <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
            <span className="font-semibold text-slate-800">Observed Customer Intent:</span>{" "}
            {activeDraft.intent_summary}
          </div>

          {/* Policy Validation Banner */}
          <div
            data-testid="draft-policy-validation"
            className={`rounded-md border p-3 text-xs ${
              activeDraft.policy_validation.valid
                ? "border-slate-200 bg-slate-50 text-slate-800"
                : "border-red-300 bg-red-50 text-red-900"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">
                Policy Validation:{" "}
                {activeDraft.policy_validation.valid ? "Passed Deterministic Checks" : "Blocked — Fix Violations"}
              </span>
              <span className="text-[11px] text-slate-600">
                Approval required: {activeDraft.requires_approval ? "Yes (Manager/Lead)" : "Operator review"}
              </span>
            </div>
            {activeDraft.policy_validation.violations.length > 0 ? (
              <ul className="mt-1.5 list-disc pl-4 text-red-800">
                {activeDraft.policy_validation.violations.map((v) => (
                  <li key={v}>{v}</li>
                ))}
              </ul>
            ) : null}
            {activeDraft.policy_validation.warnings.length > 0 ? (
              <ul className="mt-1 list-disc pl-4 text-amber-800">
                {activeDraft.policy_validation.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            ) : null}
            {activeDraft.policy_validation.reasons.length > 0 ? (
              <p className="mt-1 text-[11px] text-slate-500">
                Rules evaluated: {activeDraft.policy_validation.reasons.join(", ")}
              </p>
            ) : null}
          </div>

          {/* Proposed Resolution Card (Non-Executing Proposal Only) */}
          {activeDraft.resolution_proposal ? (
            <div
              data-testid="draft-resolution-proposal"
              className="rounded-md border border-indigo-200 bg-indigo-50/50 p-3 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-indigo-950">
                  AI Proposed Resolution: {formatEnumLabel(activeDraft.resolution_proposal.proposed_action)}
                </span>
                <span className="rounded border border-indigo-300 bg-white px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800">
                  Proposal Only — Not Executed
                </span>
              </div>
              <p className="mt-1 text-slate-800">{activeDraft.resolution_proposal.reason}</p>
              <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-slate-600">
                <span>
                  Expected Role: <strong>{formatEnumLabel(activeDraft.resolution_proposal.expected_operator_role)}</strong>
                </span>
                {activeDraft.resolution_proposal.preconditions.length > 0 ? (
                  <span>
                    Preconditions: {activeDraft.resolution_proposal.preconditions.join("; ")}
                  </span>
                ) : null}
              </div>
              {activeDraft.resolution_proposal.unresolved_uncertainty.length > 0 ? (
                <p className="mt-1 text-[11px] text-amber-800">
                  Uncertainty / Missing Info:{" "}
                  {activeDraft.resolution_proposal.unresolved_uncertainty.join(", ")}
                </p>
              ) : null}
            </div>
          ) : null}

          {/* Evidence & Provenance */}
          <div className="rounded-md border border-slate-200 p-3 text-xs" data-testid="draft-evidence-provenance">
            <h3 className="font-semibold text-slate-800">Evidence &amp; Provenance</h3>
            {activeDraft.evidence_references.length === 0 ? (
              <p className="mt-1 text-slate-500">No evidence references attached.</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {activeDraft.evidence_references.map((ev) => {
                  const badge = getProvenanceBadge(ev.provenance);
                  return (
                    <li key={ev.ref_id} className="rounded border border-slate-100 bg-slate-50 p-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                          {badge.label}
                        </span>
                        <span className="font-mono text-[11px] text-slate-600">{ev.ref_id}</span>
                        {ev.is_mock_source ? (
                          <span className="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[10px] text-slate-600">
                            Mock Adapter Source
                          </span>
                        ) : null}
                      </div>
                      <p className="mt-1 text-slate-700">{ev.summary}</p>
                    </li>
                  );
                })}
              </ul>
            )}
            {activeDraft.missing_information.length > 0 ? (
              <p className="mt-2 text-[11px] text-amber-800">
                Missing / Unknown: {activeDraft.missing_information.join(", ")}
              </p>
            ) : null}
          </div>

          {/* Draft Editor & Operator Decision / Simulated Delivery Actions */}
          <div className="space-y-3 rounded-md border border-slate-200 p-3">
            <div className="flex items-center justify-between">
              <label htmlFor="draft-editor-textarea" className="text-xs font-semibold text-slate-800">
                Customer-Facing Response Text
              </label>
              <span className="text-[11px] text-slate-500">
                Author: {activeDraft.created_by}
                {activeDraft.reviewed_by ? ` · Reviewed by ${activeDraft.reviewed_by}` : ""}
              </span>
            </div>
            <textarea
              id="draft-editor-textarea"
              data-testid="draft-editor-textarea"
              rows={5}
              value={editText}
              disabled={!isEditable || busyAction !== null}
              onChange={(e) => setDraftEditOverride({ key: activeDraftKey, text: e.target.value })}
              className="w-full rounded border border-slate-300 p-2.5 text-xs text-slate-900 focus:border-slate-500 focus:outline-hidden disabled:bg-slate-50"
            />
            {activeDraft.original_text !== activeDraft.response_text ? (
              <p className="text-[11px] text-slate-500">
                Original AI draft differs from edited text (original preserved in backend audit log).
              </p>
            ) : null}

            {isEditable ? (
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  placeholder="Optional edit note..."
                  value={editNote}
                  onChange={(e) => setEditNote(e.target.value)}
                  className="min-w-48 flex-1 rounded border border-slate-300 px-2.5 py-1.5 text-xs"
                />
                <button
                  type="button"
                  data-testid="save-draft-edit-button"
                  disabled={!textModifiedLocally || !editText.trim() || busyAction !== null}
                  onClick={() => void handleSaveEdit()}
                  className="rounded border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {busyAction === "edit" ? "Saving..." : "Save Edit & Revalidate"}
                </button>
                {activeDraft.status === "EDITED" || activeDraft.status === "NEEDS_REVIEW" ? (
                  <button
                    type="button"
                    data-testid="submit-draft-approval-button"
                    disabled={
                      textModifiedLocally || !activeDraft.policy_validation.valid || busyAction !== null
                    }
                    onClick={() => void handleSubmitApproval()}
                    className="rounded border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-900 hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Submit for Approval
                  </button>
                ) : null}
              </div>
            ) : null}

            {/* Approval Decision Bar */}
            {isDecidable ? (
              <div className="border-t border-slate-200 pt-3">
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    placeholder="Reviewer comment (optional)..."
                    value={decisionComment}
                    onChange={(e) => setDecisionComment(e.target.value)}
                    className="min-w-48 flex-1 rounded border border-slate-300 px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    data-testid="approve-draft-button"
                    disabled={
                      textModifiedLocally ||
                      !activeDraft.policy_validation.valid ||
                      (activeDraft.requires_approval && !canApprove) ||
                      isCreatorSelf ||
                      busyAction !== null
                    }
                    onClick={() => void handleDecision("APPROVED")}
                    className="rounded border border-emerald-700 bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Approve Draft
                  </button>
                  <button
                    type="button"
                    data-testid="reject-draft-button"
                    disabled={
                      (activeDraft.requires_approval && !canApprove) ||
                      isCreatorSelf ||
                      busyAction !== null
                    }
                    onClick={() => void handleDecision("REJECTED")}
                    className="rounded border border-red-300 bg-white px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Reject Draft
                  </button>
                </div>
                {activeDraft.requires_approval && !canApprove ? (
                  <p className="mt-1.5 text-[11px] text-amber-800" data-testid="draft-rbac-notice">
                    Role &ldquo;{operatorRole}&rdquo; cannot approve manager-gated drafts (requires support_manager, ops_lead, or admin).
                  </p>
                ) : null}
                {isCreatorSelf ? (
                  <p className="mt-1.5 text-[11px] text-amber-800" data-testid="draft-self-approval-notice">
                    Separation of duties: the draft creator ({activeDraft.created_by}) cannot self-approve this draft.
                  </p>
                ) : null}
              </div>
            ) : null}

            {/* Simulated Delivery Bar */}
            {["APPROVED", "READY_FOR_DELIVERY", "DELIVERY_FAILED", "SENT"].includes(activeDraft.status) ? (
              <div className="border-t border-slate-200 pt-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] text-slate-600">
                    Delivery Mode: <strong>Simulated Mock Adapter Only</strong> (real customers are not contacted in Stage 3)
                  </span>
                  {activeDraft.status !== "SENT" ? (
                    <button
                      type="button"
                      data-testid="simulate-delivery-button"
                      disabled={!canDeliver || busyAction !== null}
                      onClick={() => void handleDeliver()}
                      className="rounded border border-blue-700 bg-blue-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {busyAction === "deliver"
                        ? "Simulating..."
                        : activeDraft.status === "DELIVERY_FAILED"
                          ? "Retry Simulated Delivery"
                          : "Simulate Delivery"}
                    </button>
                  ) : null}
                </div>
                {activeDraft.deliveries.length > 0 ? (
                  <ul className="mt-2 space-y-1 text-[11px]" data-testid="draft-delivery-history">
                    {activeDraft.deliveries.map((del) => (
                      <li
                        key={del.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                      >
                        <span>
                          <strong>{formatEnumLabel(del.status)}</strong> via {del.adapter_name}{" "}
                          {del.is_simulated ? "(Simulated — No Real Send)" : ""}
                        </span>
                        <span className="font-mono text-slate-600">
                          {del.external_reference ?? del.error_message ?? del.id} ·{" "}
                          {formatTimestamp(del.created_at)}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
