"use client";

import { useState } from "react";
import {
  formatEnumLabel,
  formatTimestamp,
  getPriorityMeta,
  SAFETY_RISK_TYPES,
} from "@/lib/badges";
import { assessCase, BackendApiError } from "@/lib/client-api";
import type { AssessCaseResponse, CaseRead, EvidenceRecord, RiskAssessmentRead } from "@/lib/types";

interface RiskAssessmentPanelProps {
  caseData: CaseRead;
  assessments: readonly RiskAssessmentRead[];
  onAssessed: () => Promise<void>;
}

function renderEvidenceItem(item: EvidenceRecord | Record<string, unknown>, idx: number) {
  const text = typeof item.text === "string" ? item.text : JSON.stringify(item);
  const source = typeof item.source === "string" ? item.source : "unknown";
  const riskType = typeof item.risk_type === "string" ? item.risk_type : null;

  return (
    <li
      key={`${idx}-${text}`}
      className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
    >
      <p className="font-medium text-slate-900">&ldquo;{text}&rdquo;</p>
      <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-slate-600">
        <span>Source: {formatEnumLabel(source)}</span>
        {riskType ? <span>· Risk: {formatEnumLabel(riskType)}</span> : null}
      </div>
    </li>
  );
}

export function RiskAssessmentPanel({
  caseData,
  assessments,
  onAssessed,
}: RiskAssessmentPanelProps) {
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [latestRunMeta, setLatestRunMeta] = useState<AssessCaseResponse | null>(null);

  const latest = assessments[0] ?? null;
  const safetyFlags = (latest?.risk_types ?? []).filter((r) => SAFETY_RISK_TYPES.has(r));
  const isP0Safety = caseData.priority === "P0_CRITICAL" || safetyFlags.length > 0;

  async function handleRunAssessment() {
    if (running) {
      return;
    }
    setRunning(true);
    setError(null);
    try {
      const result = await assessCase(caseData.case_reference);
      setLatestRunMeta(result);
      await onAssessed();
    } catch (err) {
      if (err instanceof BackendApiError) {
        setError(`${err.detail} (HTTP ${err.status})`);
      } else {
        setError(err instanceof Error ? err.message : "Failed to run assessment");
      }
    } finally {
      setRunning(false);
    }
  }

  return (
    <section
      aria-label="Risk assessment"
      className={`rounded-lg border bg-white p-5 shadow-sm ${
        isP0Safety ? "border-red-300" : "border-slate-200"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
            Risk Assessment & Intelligence
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Deterministic Python assessment ({assessments.length} recorded)
          </p>
        </div>

        <button
          type="button"
          onClick={handleRunAssessment}
          disabled={running}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {running ? "Running..." : "Re-run Assessment"}
        </button>
      </div>

      {error ? (
        <div
          role="alert"
          className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
        >
          {error}
        </div>
      ) : null}

      {isP0Safety ? (
        <div
          data-testid="safety-override-banner"
          className="mt-4 rounded-md border border-red-300 bg-red-50 px-3.5 py-2.5 text-xs text-red-900"
        >
          <p className="font-semibold">
            P0 Safety Override Active
            {latestRunMeta?.applied_override ? ` (${latestRunMeta.applied_override})` : ""}
          </p>
          <p className="mt-1">
            Immediate safety escalation required regardless of tone, follower count, or missing
            order numbers.
            {safetyFlags.length > 0
              ? ` Hazards: ${safetyFlags.map(formatEnumLabel).join(", ")}.`
              : ""}
          </p>
        </div>
      ) : null}

      {!latest ? (
        <p className="mt-4 text-sm italic text-slate-500">
          No persisted risk assessment found for this case yet.
        </p>
      ) : (
        <div className="mt-4 space-y-4">
          <div className="grid grid-cols-2 gap-3 rounded-md border border-slate-100 bg-slate-50 p-3 text-xs sm:grid-cols-4">
            <div>
              <span className="block text-slate-500">Priority</span>
              <span
                className={`mt-1 inline-flex rounded px-2 py-0.5 text-xs ${getPriorityMeta(latest.priority).badgeClass}`}
              >
                {getPriorityMeta(latest.priority).label}
              </span>
            </div>
            <div>
              <span className="block text-slate-500">Risk Score</span>
              <span className="mt-1 block font-semibold text-slate-900">
                {latest.risk_score !== null ? `${latest.risk_score.toFixed(1)} / 100` : "Override (N/A)"}
              </span>
            </div>
            <div>
              <span className="block text-slate-500">Confidence</span>
              <span className="mt-1 block font-semibold text-slate-900">
                {latest.confidence !== null ? `${Math.round(latest.confidence * 100)}%` : "—"}
              </span>
            </div>
            <div>
              <span className="block text-slate-500">Human Review</span>
              <span
                className={`mt-1 block font-semibold ${
                  latest.requires_human_review ? "text-amber-800" : "text-slate-700"
                }`}
              >
                {latest.requires_human_review ? "Required" : "Not flagged"}
              </span>
            </div>
          </div>

          <div>
            <h3 className="text-xs font-semibold text-slate-600">Explanation</h3>
            <p className="mt-1 text-sm text-slate-800" data-testid="assessment-explanation">
              {latest.explanation}
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              Assessed at {formatTimestamp(latest.assessed_at)}
            </p>
          </div>

          <div>
            <h3 className="text-xs font-semibold text-slate-600">Detected Risk Signals</h3>
            {latest.risk_types.length === 0 ? (
              <p className="mt-1 text-xs italic text-slate-400">None detected</p>
            ) : (
              <div className="mt-1.5 flex flex-wrap gap-1.5" data-testid="assessment-risk-types">
                {latest.risk_types.map((risk) => (
                  <span
                    key={risk}
                    className={`rounded px-2 py-0.5 text-xs font-medium ${
                      SAFETY_RISK_TYPES.has(risk)
                        ? "border border-red-200 bg-red-100 text-red-900"
                        : "border border-slate-200 bg-slate-100 text-slate-800"
                    }`}
                  >
                    {formatEnumLabel(risk)}
                  </span>
                ))}
              </div>
            )}
          </div>

          {latest.evidence.length > 0 ? (
            <div>
              <h3 className="text-xs font-semibold text-slate-600">Supporting Evidence</h3>
              <ul className="mt-1.5 space-y-1.5">
                {latest.evidence.map((ev, idx) => renderEvidenceItem(ev, idx))}
              </ul>
            </div>
          ) : null}

          {latest.missing_information.length > 0 ? (
            <div>
              <h3 className="text-xs font-semibold text-slate-600">Missing Information</h3>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {latest.missing_information.map((field) => (
                  <span
                    key={field}
                    className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 font-mono text-[11px] text-amber-900"
                  >
                    {field}
                  </span>
                ))}
              </div>
            </div>
          ) : null}

          {latestRunMeta?.score_breakdown ? (
            <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs">
              <p className="font-semibold text-slate-700">Score Breakdown (Latest Re-run)</p>
              <div className="mt-2 grid grid-cols-3 gap-2 text-slate-600">
                <span>Severity: {latestRunMeta.score_breakdown.risk_severity}</span>
                <span>Impact: {latestRunMeta.score_breakdown.customer_impact}</span>
                <span>Time: {latestRunMeta.score_breakdown.time_sensitivity}</span>
                <span>History: {latestRunMeta.score_breakdown.unresolved_history}</span>
                <span>Public: {latestRunMeta.score_breakdown.public_exposure}</span>
                <span className="font-semibold text-slate-900">
                  Weighted: {latestRunMeta.score_breakdown.weighted_score}
                </span>
              </div>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
