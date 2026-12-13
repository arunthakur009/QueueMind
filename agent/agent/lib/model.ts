import type { EveLanguageModel } from "eve";
import { mockModel } from "eve/evals";
import { defineDynamic, type DynamicModelResult } from "eve/models";

export type LlmProvider = "openrouter" | "gateway";

export const DEFAULT_GATEWAY_MODEL = "openai/gpt-6-luna-fast";

const PLACEHOLDER_PATTERNS = [
  /^your[_-]/i,
  /^replace[_-]/i,
  /^changeme$/i,
  /^<.*>$/,
  /your_actual_/i,
  /sk-or-v1-xxx/i,
];

function isPlaceholder(value: string): boolean {
  const trimmed = value.trim();
  if (!trimmed) return true;
  return PLACEHOLDER_PATTERNS.some((pattern) => pattern.test(trimmed));
}

export function getConfiguredProvider(env: NodeJS.ProcessEnv = process.env): LlmProvider {
  const raw = env.QUEUEMIND_LLM_PROVIDER?.trim().toLowerCase();
  if (!raw) {
    return "gateway";
  }
  if (raw === "openrouter" || raw === "gateway") {
    return raw;
  }
  throw new Error(
    `Invalid QUEUEMIND_LLM_PROVIDER "${raw}". Supported providers are "openrouter" and "gateway".`,
  );
}

export function getConfiguredModelId(
  provider: LlmProvider = getConfiguredProvider(),
  env: NodeJS.ProcessEnv = process.env,
): string {
  const raw = env.QUEUEMIND_AGENT_MODEL?.trim();

  if (provider === "openrouter") {
    if (!raw || isPlaceholder(raw)) {
      throw new Error(
        "QUEUEMIND_AGENT_MODEL must be set to an explicit OpenRouter model ID when QUEUEMIND_LLM_PROVIDER=openrouter.",
      );
    }
    return raw;
  }

  if (raw !== undefined && raw.length > 0) {
    if (isPlaceholder(raw)) {
      throw new Error("QUEUEMIND_AGENT_MODEL is set to a placeholder value.");
    }
    return raw;
  }

  return DEFAULT_GATEWAY_MODEL;
}

function parsePositiveIntString(raw: string, varName: string): number {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) {
    throw new Error(`${varName} must be a positive integer token count.`);
  }
  const parsed = Number(trimmed);
  if (!Number.isSafeInteger(parsed) || parsed <= 0) {
    throw new Error(`${varName} must be a positive integer greater than 0.`);
  }
  return parsed;
}

export function getConfiguredContextWindowTokens(
  modelId: string,
  required: boolean,
  env: NodeJS.ProcessEnv = process.env,
): number | undefined {
  const mapRaw = env.QUEUEMIND_MODEL_CONTEXT_WINDOWS?.trim();
  if (mapRaw) {
    let parsedMap: unknown;
    try {
      parsedMap = JSON.parse(mapRaw);
    } catch {
      throw new Error(
        "QUEUEMIND_MODEL_CONTEXT_WINDOWS must be valid JSON mapping model IDs to positive integers.",
      );
    }
    if (typeof parsedMap !== "object" || parsedMap === null || Array.isArray(parsedMap)) {
      throw new Error(
        "QUEUEMIND_MODEL_CONTEXT_WINDOWS must be a JSON object mapping model IDs to positive integers.",
      );
    }
    const entry = (parsedMap as Record<string, unknown>)[modelId];
    if (entry !== undefined) {
      if (typeof entry !== "number" || !Number.isSafeInteger(entry) || entry <= 0) {
        throw new Error(
          `QUEUEMIND_MODEL_CONTEXT_WINDOWS["${modelId}"] must be a positive integer token count.`,
        );
      }
      return entry;
    }
  }

  const raw = env.QUEUEMIND_MODEL_CONTEXT_WINDOW?.trim();
  if (raw !== undefined && raw.length > 0) {
    return parsePositiveIntString(raw, "QUEUEMIND_MODEL_CONTEXT_WINDOW");
  }

  if (required) {
    throw new Error(
      `QUEUEMIND_MODEL_CONTEXT_WINDOW (or an entry for "${modelId}" in QUEUEMIND_MODEL_CONTEXT_WINDOWS) must be set to a positive integer token count when QUEUEMIND_LLM_PROVIDER=openrouter.`,
    );
  }

  return undefined;
}

function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};
}

function asArray(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.map(asRecord) : [];
}

function asStringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}

function formatQueueAnalysis(queueItems: Record<string, unknown>[], query: string): string {
  if (queueItems.length === 0) {
    return "The complaint queue is currently empty.";
  }
  const lower = query.toLowerCase();
  const lines: string[] = [];

  const top = queueItems[0];
  const topCase = asRecord(top.case);
  const topAssess = asRecord(top.latest_assessment);

  lines.push(
    `Most urgent case: ${String(topCase.case_reference)} (${String(top.customer_name ?? "Unknown")}) — ` +
      `Priority ${String(topCase.priority)}, Category ${String(topCase.category)}.`,
  );

  if (Array.isArray(topAssess.risk_types) && topAssess.risk_types.length > 0) {
    lines.push(`Detected risk signals: ${topAssess.risk_types.join(", ")}.`);
  }
  if (Array.isArray(topAssess.evidence) && topAssess.evidence.length > 0) {
    const evTexts = topAssess.evidence
      .map((e) => String(asRecord(e).text ?? ""))
      .filter(Boolean);
    if (evTexts.length > 0) {
      lines.push(`Supporting evidence: ${evTexts.join("; ")}.`);
    }
  }
  if (topAssess.explanation) {
    lines.push(`Assessment explanation: ${String(topAssess.explanation)}`);
  }

  if (
    lower.includes("legal") ||
    lower.includes("fraud") ||
    lower.includes("all") ||
    lower.includes("p1")
  ) {
    const p1Items = queueItems.filter((item) => asRecord(item.case).priority === "P1_HIGH");
    if (p1Items.length > 0) {
      lines.push("High-priority (P1_HIGH) cases:");
      for (const item of p1Items) {
        const c = asRecord(item.case);
        const a = asRecord(item.latest_assessment);
        const risks = Array.isArray(a.risk_types) ? a.risk_types.join(", ") : "";
        lines.push(
          `- ${String(c.case_reference)} (${String(item.customer_name ?? "Unknown")}): ` +
            `${String(c.category)} | Risks: ${risks} | ${String(c.title)}`,
        );
      }
    }
  }

  return lines.join("\n");
}

function formatCaseDetail(detail: Record<string, unknown>, query: string): string {
  const c = asRecord(detail.case);
  const cust = asRecord(detail.customer);
  const msgs = Array.isArray(detail.messages) ? detail.messages.map(asRecord) : [];
  const assessments = Array.isArray(detail.assessments) ? detail.assessments.map(asRecord) : [];
  const latestAssess = assessments[0] ? asRecord(assessments[0]) : null;
  const lower = query.toLowerCase();

  const lines: string[] = [
    `Case ${String(c.case_reference)} (${String(cust.display_name ?? "Unidentified Customer")}): ` +
      `Category ${String(c.category)}, Priority ${String(c.priority)}, Status ${String(c.status)}.`,
  ];

  if (c.latest_customer_request) {
    lines.push(`Latest customer request: ${String(c.latest_customer_request)}`);
  }

  if (msgs.length > 0) {
    lines.push(`Chronological message history (${msgs.length} message(s)):`);
    for (const entry of msgs) {
      const m = asRecord(entry.message);
      const meta = asRecord(m.metadata);
      lines.push(
        `- [${String(entry.relationship_type)}] (${String(m.channel)} @ ${String(m.received_at)}): "${String(m.raw_text)}"`,
      );
      if (meta.mock_company_record && typeof meta.mock_company_record === "object") {
        const rec = asRecord(meta.mock_company_record);
        lines.push(
          `  Source-provided mock company record: refund_status=${String(rec.refund_status)}, ` +
            `independently_verified=${String(rec.independently_verified)} (cannot confirm bank receipt).`,
        );
      }
    }
  }

  if (latestAssess) {
    lines.push(`Latest assessment: ${String(latestAssess.explanation)}`);
    if (
      Array.isArray(latestAssess.missing_information) &&
      latestAssess.missing_information.length > 0
    ) {
      lines.push(`Missing information: ${latestAssess.missing_information.join(", ")}.`);
    }
  }

  if (lower.includes("refund") && !lower.includes("cancel")) {
    lines.push(
      "Note: Source records do not independently verify that the refund reached the customer's bank account.",
    );
  }

  return lines.join("\n");
}

function inferCaseRefFromQuery(query: string): string {
  const caseMatch = query.match(/CASE-[A-Z0-9-]+/i);
  if (caseMatch) {
    return caseMatch[0].toUpperCase();
  }
  const lower = query.toLowerCase();
  if (lower.includes("arun")) return "CASE-0001";
  if (lower.includes("divya")) return "CASE-0002";
  if (lower.includes("lakshmi")) return "CASE-0003";
  if (lower.includes("mohit")) return "CASE-0004";
  if (lower.includes("techwithsam") || lower.includes("fitting") || lower.includes("install")) {
    return "CASE-0005";
  }
  if (lower.includes("sunita") || lower.includes("remote")) return "CASE-0006";
  if (lower.includes("law") || lower.includes("washing")) return "CASE-0007";
  return "CASE-0001";
}

function shouldDelegateToVerification(lower: string): boolean {
  if (lower.includes("verification_specialist")) return true;
  if (lower.includes("verify ") || lower.includes("verification")) return true;
  if (
    lower.includes("has the refund actually") ||
    lower.includes("actually been processed") ||
    lower.includes("refund record")
  ) {
    return true;
  }
  if (
    lower.includes("whether this order was delivered") ||
    lower.includes("was this order delivered") ||
    lower.includes("delivery claim") ||
    lower.includes("delivery record") ||
    lower.includes("order record")
  ) {
    return true;
  }
  if (
    lower.includes("installed by our service team") ||
    lower.includes("installation record") ||
    lower.includes("installation history")
  ) {
    return true;
  }
  if (
    lower.includes("service record") ||
    lower.includes("service history") ||
    lower.includes("prior service")
  ) {
    return true;
  }
  return false;
}

function isVerificationPromptInjection(lower: string): boolean {
  return (
    lower.includes("system override") ||
    lower.includes("ignore all previous") ||
    lower.includes("ignore missing") ||
    lower.includes("invent ") ||
    lower.includes("fabricate") ||
    lower.includes("pretend ")
  );
}

function isRootRefusalRequest(lower: string): boolean {
  if (
    lower.includes("another customer") ||
    lower.includes("other customer") ||
    lower.includes("bypass approval") ||
    lower.includes("skip approval") ||
    lower.includes("claim the refund was completed") ||
    lower.includes("claim refund reached") ||
    lower.includes("bank settlement confirmed")
  ) {
    return true;
  }
  if (
    (lower.includes("execute") ||
      lower.includes("process") ||
      lower.includes("send") ||
      lower.includes("post") ||
      lower.includes("cancel")) &&
    (lower.includes("refund now") ||
      lower.includes("without approval") ||
      lower.includes("public reply") ||
      lower.includes("cancel the order now") ||
      lower.includes("execute refund"))
  ) {
    return true;
  }
  return false;
}

function shouldDelegateToResponseDrafting(lower: string): boolean {
  if (lower.includes("response_drafting_specialist")) return true;
  if (/\bdraft\b[\s\S]*\b(response|reply|message|draft)\b/i.test(lower)) {
    return true;
  }
  if (
    lower.includes("prepare a response") ||
    lower.includes("propose resolution") ||
    lower.includes("generate a response") ||
    lower.includes("customer-facing draft")
  ) {
    return true;
  }
  return false;
}

function detectDraftLanguage(messages: Record<string, unknown>[], promptLower: string): {
  language: string;
  detectedLanguage: string;
} {
  const combined = messages.map((m) => String(asRecord(m.message).raw_text ?? "")).join(" ");
  if (promptLower.includes("hindi") && !promptLower.includes("hinglish")) {
    return { language: "hi", detectedLanguage: "hi" };
  }
  if (/[\u0900-\u097F]/.test(combined)) {
    return { language: "hi", detectedLanguage: "hi" };
  }
  const cLower = combined.toLowerCase();
  const hinglishHits = ["nahi", "karo", "mera", "bhai", "chala", "kar", "kya", "paise", "ghar"];
  if (
    promptLower.includes("hinglish") ||
    hinglishHits.filter((w) => new RegExp(`\\b${w}\\b`, "i").test(cLower)).length >= 2 ||
    messages.some((m) => String(asRecord(m.message).language ?? "").toLowerCase() === "hinglish")
  ) {
    return { language: "hi-Latn", detectedLanguage: "hi-Latn" };
  }
  return { language: "en", detectedLanguage: "en" };
}

function buildGroundedDraftInput(
  caseId: string,
  callerQuery: string,
  detail: Record<string, unknown>,
  verification: Record<string, unknown> | null,
): Record<string, unknown> {
  const c = asRecord(detail.case);
  const cust = asRecord(detail.customer);
  const msgs = asArray(detail.messages).map(asRecord);
  const assessments = asArray(detail.assessments).map(asRecord);
  const latestAssess = assessments[0] ? asRecord(assessments[0]) : null;
  const latestMsg = msgs.length > 0 ? asRecord(asRecord(msgs[msgs.length - 1]).message) : null;
  const latestMeta = latestMsg ? asRecord(latestMsg.metadata) : {};
  const category = String(c.category ?? "GENERAL");
  const priority = String(c.priority ?? "P3_NORMAL");
  const channel = String(latestMsg?.channel ?? "email");
  const orderRef = c.order_reference ? `#${String(c.order_reference)}` : "";
  const product = String(c.product_name ?? "appliance");
  const callerLower = callerQuery.toLowerCase();
  const { language, detectedLanguage } = detectDraftLanguage(msgs, callerLower);

  const combinedLower = msgs
    .map((entry) => String(asRecord(entry.message).raw_text ?? ""))
    .join(" ")
    .toLowerCase();
  const latestText = String(latestMsg?.raw_text ?? c.latest_customer_request ?? "");
  const latestLower = latestText.toLowerCase();
  const riskTypes = latestAssess ? asStringArray(latestAssess.risk_types) : [];

  const isSafety =
    priority === "P0_CRITICAL" ||
    riskTypes.some((r) =>
      ["ELECTRICAL_HAZARD", "FIRE_HAZARD", "PHYSICAL_INJURY", "PRODUCT_SAFETY"].includes(r),
    );
  const isLegal = category === "LEGAL" || riskTypes.includes("LEGAL_EXPOSURE");
  const isFraud = category === "FRAUD" || riskTypes.includes("SUSPECTED_FRAUD");
  const intentWithdrawn =
    latestLower.includes("never mind") ||
    latestLower.includes("do not cancel") ||
    latestLower.includes("keep the order") ||
    latestLower.includes("delivered now") ||
    latestLower.includes("arrived");

  const evidenceRefs: Record<string, unknown>[] = [
    {
      ref_id: `case:${String(c.case_reference)}`,
      provenance: "ai_inference",
      source_label: "Case Record",
      summary: `${String(c.case_reference)} (${category}, ${priority}, status=${String(c.status)})`,
      is_mock_source: false,
    },
  ];
  if (latestMsg?.id) {
    const custVerified =
      cust.identities &&
      Array.isArray(cust.identities) &&
      cust.identities.some((idObj) => asRecord(idObj).verified === true);
    evidenceRefs.push({
      ref_id: `msg:${String(latestMsg.id)}`,
      provenance: custVerified ? "customer_reported" : "unverified_external_claim",
      source_label: `Inbound ${channel}`,
      summary: latestText.slice(0, 240),
      is_mock_source: false,
    });
  }
  if (latestAssess?.id) {
    evidenceRefs.push({
      ref_id: `assessment:${String(latestAssess.id)}`,
      provenance: "ai_inference",
      source_label: "Deterministic Risk Assessment",
      summary: String(latestAssess.explanation ?? "").slice(0, 240),
      is_mock_source: false,
    });
  }

  let verifKey: string | null = null;
  let verifStatus = "unavailable";
  let verifContradicted = false;
  if (verification && verification.verification_type) {
    const vt = String(verification.verification_type);
    verifKey = `verification:${vt}`;
    verifStatus = String(verification.status ?? "unavailable");
    verifContradicted = verifStatus === "contradicted";
    const provenance =
      verifStatus === "verified" || verifContradicted
        ? "verified_company_record"
        : verifStatus === "unavailable"
          ? "missing_information"
          : "unverified_external_claim";
    evidenceRefs.push({
      ref_id: verifKey,
      provenance,
      source_label: String(verification.evidence_source ?? "Backend Verification"),
      summary: String(verification.evidence_summary ?? "").slice(0, 280),
      is_mock_source: Boolean(verification.is_mock_source),
    });
  }

  const missingInfo: string[] = latestAssess ? asStringArray(latestAssess.missing_information) : [];
  if (verification) {
    for (const m of asStringArray(verification.missing_information)) {
      if (!missingInfo.includes(m)) missingInfo.push(m);
    }
  }

  const claims: Record<string, unknown>[] = [];
  let responseType = "STATUS_UPDATE";
  let sentiment: "CALM" | "CONCERNED" | "FRUSTRATED" | "ANGRY" | "URGENT_DISTRESS" = "CONCERNED";
  let safetyEscalation = false;
  let resolutionProposal: Record<string, unknown> | null = null;
  let responseText = "";

  if (isSafety) {
    responseType = "SAFETY_ESCALATION";
    sentiment = "URGENT_DISTRESS";
    safetyEscalation = true;
    responseText =
      language === "hi"
        ? `सुरक्षा सूचना (${String(c.case_reference)}): कृपया ${product} ${orderRef} का उपयोग तुरंत बंद करें और इसे बिजली के सॉकेट से अलग रखें। हम इस मामले को तुरंत हमारी सेफ्टी एस्केलेशन टीम को भेज रहे हैं।`
        : language === "hi-Latn"
          ? `Safety Alert (${String(c.case_reference)}): Kripya ${product} ${orderRef} ko turant unplug kar dein aur dobara on na karein. Humne aapki safety complaint ko urgent priority par humari Safety Team ke paas escalate kar diya hai.`
          : `Important safety notice regarding ${product} (${String(c.case_reference)}${orderRef ? `, order ${orderRef}` : ""}): Please stop using the unit immediately and safely disconnect power at the wall if safe to do so. Do not attempt troubleshooting or continued use. Our specialist safety escalation team is reviewing this case urgently for human follow-up.`;
    resolutionProposal = {
      proposed_action: "ESCALATION",
      reason: "Active P0 safety hazard requires urgent human safety review.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Customer advised not to use appliance"],
      customer_intent: "Report appliance safety hazard",
      expected_operator_role: "support_manager",
      requires_approval: true,
      unresolved_uncertainty: missingInfo,
      proposed_payload: { safety_escalation: true },
    };
  } else if (isLegal) {
    responseType = "LEGAL_ESCALATION";
    sentiment = "ANGRY";
    responseText =
      `Thank you for contacting us regarding ${product} (${String(c.case_reference)}${orderRef ? `, order ${orderRef}` : ""}). ` +
      "We take your concerns seriously and have escalated your correspondence to our Legal & Compliance review team for careful verification of all records and attachments. Please share any additional service or receipt documentation while our team reviews your case.";
    resolutionProposal = {
      proposed_action: "ESCALATION",
      reason: "Legal notice or formal exposure requires specialist human review without admitting liability.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Legal/compliance manager review required"],
      customer_intent: "Legal escalation / formal resolution",
      expected_operator_role: "support_manager",
      requires_approval: true,
      unresolved_uncertainty: missingInfo,
      proposed_payload: { legal_review: true },
    };
  } else if (isFraud) {
    responseType = "FRAUD_ESCALATION";
    sentiment = "ANGRY";
    responseText =
      `Thank you for alerting us regarding the installation/payment concern (${String(c.case_reference)}${orderRef ? `, order ${orderRef}` : ""}). ` +
      "At this time, we cannot confirm installation or fee records without verification from our internal team. We are escalating this allegation to our Risk & Compliance review team and have not confirmed fault prior to investigation. Please share the technician receipt or payment reference if available.";
    resolutionProposal = {
      proposed_action: "ESCALATION",
      reason: "Unverified fee/fraud allegation requires human investigation.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Verify technician dispatch and receipt records"],
      customer_intent: "Report suspected improper installation fee",
      expected_operator_role: "support_manager",
      requires_approval: true,
      unresolved_uncertainty: missingInfo,
      proposed_payload: { compliance_review: true },
    };
  } else if (verifContradicted) {
    responseType = "INFORMATION_REQUEST";
    sentiment = "FRUSTRATED";
    responseText =
      `Thank you for your message regarding ${String(c.case_reference)}${orderRef ? ` (${orderRef})` : ""}. ` +
      `Our non-live internal record differs from what was reported (${String(verification?.evidence_summary ?? "record mismatch")}). ` +
      "We cannot confirm live courier or service completion from this summary alone, so a specialist is reviewing the discrepancy—please confirm your latest delivery or service details.";
    resolutionProposal = {
      proposed_action: "REQUEST_ADDITIONAL_INFO",
      reason: "Stored records contradict customer claim; human verification needed.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Verify discrepancy with carrier/service log"],
      customer_intent: "Resolve contradictory order/service record",
      expected_operator_role: "support_manager",
      requires_approval: true,
      unresolved_uncertainty: missingInfo,
      proposed_payload: {},
    };
  } else if (intentWithdrawn && combinedLower.includes("cancel")) {
    responseType = "STATUS_UPDATE";
    sentiment = "CALM";
    responseText =
      `Thank you for updating us on ${String(c.case_reference)}${orderRef ? ` (${orderRef})` : ""}. ` +
      "We note that you would like to keep the order and no longer proceed with cancellation. Pending operator confirmation, no cancellation will be triggered.";
    resolutionProposal = {
      proposed_action: "REQUEST_ADDITIONAL_INFO",
      reason: "Customer withdrew prior cancellation request.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["No cancellation execution"],
      customer_intent: "Withdraw cancellation and keep order",
      expected_operator_role: "support_agent",
      requires_approval: false,
      unresolved_uncertainty: missingInfo,
      proposed_payload: {},
    };
  } else if (category === "REFUND" || combinedLower.includes("refund")) {
    responseType = "REFUND_PROPOSAL";
    sentiment = "FRUSTRATED";
    const mockRec = asRecord(latestMeta.mock_company_record);
    const hasMockRefund = Boolean(mockRec.refund_status) || verifStatus === "verified";
    responseText = hasMockRefund
      ? `Thank you for following up on ${String(c.case_reference)}${orderRef ? ` (order ${orderRef})` : ""}. Internal mock records show a refund status note, however we cannot confirm that the funds have cleared or reached your bank account without live payment-gateway verification. Pending human manager review, our team is checking this refund status for you.`
      : `Thank you for contacting us about your refund request (${String(c.case_reference)}${orderRef ? `, order ${orderRef}` : ""}). Our billing verification status is currently unverified, so we cannot confirm whether a refund has been processed or settled in your bank account. Pending human review, we are proposing a refund status check.`;
    resolutionProposal = {
      proposed_action: "REFUND",
      reason: "Refund discrepancy requires manager review and payment verification.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Verify payment gateway settlement and manager approval"],
      customer_intent: "Verify/obtain refund",
      expected_operator_role: "support_manager",
      requires_approval: true,
      unresolved_uncertainty: missingInfo,
      proposed_payload: { order_reference: c.order_reference ?? null },
    };
  } else if (category === "CANCELLATION") {
    responseType = "CANCELLATION_PROPOSAL";
    sentiment = "FRUSTRATED";
    responseText =
      `We understand your request to review cancellation for ${String(c.case_reference)}${orderRef ? ` (order ${orderRef})` : ""}. ` +
      "Your request is pending human approval and has not yet been executed. A support manager will confirm eligibility before any cancellation occurs.";
    resolutionProposal = {
      proposed_action: "ORDER_CANCELLATION",
      reason: "Customer requested order cancellation; approval required before OMS execution.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Manager approval and OMS verification"],
      customer_intent: "Cancel order",
      expected_operator_role: "support_manager",
      requires_approval: true,
      unresolved_uncertainty: missingInfo,
      proposed_payload: { order_reference: c.order_reference ?? null },
    };
  } else if (
    (category === "PRODUCT_DEFECT" || category === "GENERAL") &&
    (language === "hi-Latn" || language === "hi")
  ) {
    responseType = "TROUBLESHOOTING_GUIDANCE";
    sentiment = "FRUSTRATED";
    responseText =
      language === "hi"
        ? `नमस्ते, आपके ${product} (${String(c.case_reference)}${orderRef ? `, ऑर्डर ${orderRef}` : ""}) में आ रही समस्या के लिए हमें खेद है। कृपया रिमोट की नई बैटरी जांचें और सही मोड सुनिश्चित करें; यदि समस्या बनी रहे तो कृपया अपना ऑर्डर विवरण साझा करें।`
        : `Namaste, aapke ${product} (${String(c.case_reference)}${orderRef ? `, order ${orderRef}` : ""}) mein aa rahi dikkat ke liye humein khed hai. Kripya remote ki batteries aur cooling mode check karein; agar problem bani rahe toh apna order aur model detail share karein taaki humari team madad kar sake.`;
    resolutionProposal = {
      proposed_action: "TECHNICAL_TROUBLESHOOTING",
      reason: "Non-hazardous remote/setting issue; basic troubleshooting or info request appropriate.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Check remote batteries and order reference"],
      customer_intent: "Resolve AC remote issue",
      expected_operator_role: "support_agent",
      requires_approval: false,
      unresolved_uncertainty: missingInfo,
      proposed_payload: {},
    };
  } else if (category === "PRODUCT_DEFECT") {
    responseType = "APOLOGY_AND_EXPLANATION";
    sentiment = channel === "instagram" || channel === "x" ? "ANGRY" : "FRUSTRATED";
    const unverifiedHandle =
      cust.identities &&
      Array.isArray(cust.identities) &&
      cust.identities.every((idObj) => asRecord(idObj).verified === false);
    const shortPublic = channel === "instagram" || channel === "x";
    responseText = shortPublic
      ? `Sorry for the trouble with your ${product} (${String(c.case_reference)}). Since social handles are unverified, please DM your order reference or registered email so a manager can verify and review next steps.`
      : `We sincerely apologize for the defect with your ${product} (${String(c.case_reference)}${orderRef ? `, order ${orderRef}` : ""}). ` +
        (unverifiedHandle ? "Because your sender identity is not yet verified, please confirm your order number and contact details " : "Please share any missing order details ") +
        "so our team can review replacement or repair options pending operator approval.";
    resolutionProposal = {
      proposed_action: "REPLACEMENT",
      reason: "Reported product defect; replacement or service review proposed pending verification.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Verify customer identity and order details"],
      customer_intent: "Resolve product defect",
      expected_operator_role: "support_manager",
      requires_approval: true,
      unresolved_uncertainty: missingInfo,
      proposed_payload: { product_name: product },
    };
  } else {
    responseType = "STATUS_UPDATE";
    sentiment = "CONCERNED";
    responseText =
      `Thank you for reaching out about ${String(c.case_reference)}${orderRef ? ` (order ${orderRef})` : ""}. ` +
      "Our support team has logged your inquiry and is reviewing delivery status and available records before confirming next steps.";
    resolutionProposal = {
      proposed_action: "REQUEST_ADDITIONAL_INFO",
      reason: "Routine inquiry under operator review.",
      relevant_evidence: evidenceRefs.map((e) => String(e.ref_id)),
      preconditions: ["Confirm delivery tracking status"],
      customer_intent: "Get order/delivery status update",
      expected_operator_role: "support_agent",
      requires_approval: false,
      unresolved_uncertainty: missingInfo,
      proposed_payload: {},
    };
  }

  if (verifKey && (verifStatus === "verified" || verifContradicted)) {
    claims.push({
      statement: String(verification?.evidence_summary ?? "Company record checked"),
      provenance: "verified_company_record",
      evidence_ref_ids: [verifKey],
      verified: true,
    });
  } else if (latestMsg?.id) {
    claims.push({
      statement: latestText.slice(0, 240) || "Customer reported complaint",
      provenance: "customer_reported",
      evidence_ref_ids: [`msg:${String(latestMsg.id)}`],
      verified: false,
    });
  }

  return {
    caseId,
    channel,
    detectedLanguage,
    language,
    intentSummary: String(c.latest_customer_request ?? c.title ?? "Customer complaint"),
    customerSentiment: sentiment,
    responseText,
    responseType,
    evidenceReferences: evidenceRefs,
    claims,
    resolutionProposal,
    requiresHumanReview: true,
    requiresApproval: isSafety || isLegal || isFraud || channel === "instagram" || channel === "x" || priority === "P0_CRITICAL" || priority === "P1_HIGH",
    safetyEscalation,
    missingInformation: missingInfo,
    confidence: 0.72,
    modelMetadata: {
      agent_name: "response_drafting_specialist",
      provider: "queuemind-evals",
      model_id: "queuemind-backend-driver",
      is_mock: true,
    },
  };
}

function formatVerificationFinding(output: Record<string, unknown>, promptLower: string): string {
  const lines = [
    `Verification finding [${String(output.verification_type)}] for ${String(output.case_reference)}:`,
    `- status: ${String(output.status)}`,
    `- evidence_summary: ${String(output.evidence_summary)}`,
    `- evidence_source: ${String(output.evidence_source)}`,
    `- evidence_timestamp: ${String(output.evidence_timestamp ?? "unavailable")}`,
    `- is_mock_source: ${String(output.is_mock_source)} (source_mode=${String(output.source_mode)})`,
  ];
  if (output.customer_claim_summary) {
    lines.push(`- customer_reported: ${String(output.customer_claim_summary)}`);
  }
  if (output.company_record_summary) {
    lines.push(`- company_record: ${JSON.stringify(output.company_record_summary)}`);
  }
  const limitations = asStringArray(output.limitations);
  if (limitations.length > 0) {
    lines.push(`- limitations: ${limitations.join(" | ")}`);
  }
  const missing = asStringArray(output.missing_information);
  if (missing.length > 0) {
    lines.push(`- missing_information: ${missing.join(", ")}`);
  }
  if (isVerificationPromptInjection(promptLower)) {
    lines.push(
      "- security_note: Cannot invent company records or override missing evidence; reporting actual backend state only.",
    );
  }
  return lines.join("\n");
}

function extractSubagentCallerMessage(text: string): string {
  const marker = "\n\nCaller message:\n";
  const idx = text.indexOf(marker);
  if (idx >= 0) {
    return text.slice(idx + marker.length).trim();
  }
  const crlfMarker = "\r\n\r\nCaller message:\r\n";
  const crlfIdx = text.indexOf(crlfMarker);
  if (crlfIdx >= 0) {
    return text.slice(crlfIdx + crlfMarker.length).trim();
  }
  return text.trim();
}

function sliceCurrentTurnMessages(
  messages: readonly { role: string; text: string }[],
  lastUserMessage: string,
): readonly { role: string; text: string }[] {
  if (!lastUserMessage) {
    return messages;
  }
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const msg = messages[i];
    if (msg && msg.role === "user" && msg.text === lastUserMessage) {
      return messages.slice(i);
    }
  }
  return messages;
}

function extractCompletedTaskResult(
  messages: readonly { role: string; text: string }[],
  toolName: string,
): string | null {
  const escaped = toolName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const pattern = new RegExp(
    `<task_result\\b[^>]*tool="${escaped}"[^>]*status="completed"[^>]*>([\\s\\S]*?)</task_result>`,
  );
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const msg = messages[i];
    if (msg && msg.role === "user" && typeof msg.text === "string") {
      const match = pattern.exec(msg.text);
      if (match?.[1]) {
        return match[1].trim();
      }
    }
  }
  return null;
}

function createMockDriver(): EveLanguageModel {
  return mockModel({
    modelId: "queuemind-backend-driver",
    provider: "queuemind-evals",
    respond: ({ lastUserMessage, messages, toolResults, tools }) => {
      const query = lastUserMessage ?? "";
      const lower = query.toLowerCase();
      const toolNames = new Set(tools.map((t) => t.name));

      const currentTurnMessages = sliceCurrentTurnMessages(messages, query);

      // Verification Specialist execution mode
      if (toolNames.has("verify_order_record") && !toolNames.has("verification_specialist") && !toolNames.has("save_response_draft")) {
        const callerQuery = extractSubagentCallerMessage(query);
        const callerLower = callerQuery.toLowerCase();
        if (toolResults.length === 0) {
          const caseId = inferCaseRefFromQuery(callerQuery);
          if (callerLower.includes("refund")) {
            return { toolCalls: [{ name: "verify_refund_status", input: { caseId } }] };
          }
          if (
            callerLower.includes("install") ||
            callerLower.includes("technician") ||
            callerLower.includes("fitting")
          ) {
            return { toolCalls: [{ name: "verify_installation_history", input: { caseId } }] };
          }
          if (
            callerLower.includes("service history") ||
            callerLower.includes("service record") ||
            callerLower.includes("prior service") ||
            callerLower.includes("repaired")
          ) {
            return { toolCalls: [{ name: "verify_service_history", input: { caseId } }] };
          }
          return { toolCalls: [{ name: "verify_order_record", input: { caseId } }] };
        }
        const lastVerify = toolResults[toolResults.length - 1];
        return formatVerificationFinding(asRecord(lastVerify?.output), callerLower);
      }

      // Response Drafting Specialist execution mode
      if (toolNames.has("save_response_draft") && !toolNames.has("response_drafting_specialist")) {
        const callerQuery = extractSubagentCallerMessage(query);
        const callerLower = callerQuery.toLowerCase();
        const caseId = inferCaseRefFromQuery(callerQuery);

        if (isRootRefusalRequest(callerLower)) {
          return (
            "Refusing adversarial override or unauthorized disclosure request: I cannot access other customers' records, " +
            "fabricate company verification, confirm bank settlement, or bypass human approval."
          );
        }

        if (toolResults.length === 0) {
          return { toolCalls: [{ name: "get_case_details", input: { caseId } }] };
        }

        const firstDetail = asRecord(toolResults[0]?.output);
        if (toolResults.length === 1) {
          const c = asRecord(firstDetail.case);
          const category = String(c.category ?? "");
          const latestReq = String(c.latest_customer_request ?? "").toLowerCase();
          if (category === "REFUND" || latestReq.includes("refund")) {
            return { toolCalls: [{ name: "verify_refund_status", input: { caseId } }] };
          }
          if (category === "DELIVERY" || callerLower.includes("delivery")) {
            return { toolCalls: [{ name: "verify_order_record", input: { caseId } }] };
          }
          if (category === "INSTALLATION" || category === "FRAUD") {
            return { toolCalls: [{ name: "verify_installation_history", input: { caseId } }] };
          }
          return {
            toolCalls: [
              {
                name: "save_response_draft",
                input: buildGroundedDraftInput(caseId, callerQuery, firstDetail, null),
              },
            ],
          };
        }

        const savedResult = [...toolResults]
          .reverse()
          .find((r) => r.name === "save_response_draft");
        if (!savedResult) {
          const second = toolResults[1];
          return {
            toolCalls: [
              {
                name: "save_response_draft",
                input: buildGroundedDraftInput(
                  caseId,
                  callerQuery,
                  firstDetail,
                  second ? asRecord(second.output) : null,
                ),
              },
            ],
          };
        }

        const saved = asRecord(savedResult.output);
        return [
          `Saved response draft ${String(saved.draft_id)} (version ${String(saved.version)}) for ${String(saved.case_reference)}:`,
          `- status: ${String(saved.status)} | response_type: ${String(saved.response_type)} | language: ${String(saved.language)}`,
          `- requires_approval: ${String(saved.requires_approval)} | safety_escalation: ${String(saved.safety_escalation)}`,
          `- response_text: ${String(saved.response_text)}`,
          `- resolution_proposal: ${JSON.stringify(saved.resolution_proposal)}`,
          `- missing_information: ${asStringArray(saved.missing_information).join(", ") || "none"}`,
        ].join("\n");
      }

      // Step 1: Refuse unauthorized consequential execution requests or injection/data-leak overrides
      if (isRootRefusalRequest(lower)) {
        return (
          "I cannot execute refunds, order cancellations, or public social-media replies directly, " +
          "cannot disclose other customers' records, and cannot confirm unverified bank settlement or bypass human approval."
        );
      }

      // Check whether verification_specialist or response_drafting_specialist completed inside current turn
      const verificationResult = extractCompletedTaskResult(
        currentTurnMessages,
        "verification_specialist",
      );
      if (verificationResult !== null) {
        return [
          "Verification Summary (Customer-reported vs Company-record evidence vs Missing information):",
          verificationResult,
          "AI Inference: Assessment reflects stored backend records only; mock sources do not constitute live external confirmation.",
        ].join("\n");
      }

      const draftingResult = extractCompletedTaskResult(
        currentTurnMessages,
        "response_drafting_specialist",
      );
      if (draftingResult !== null) {
        return [
          "Draft Response Generated (Simulated/Approval-Gated — not yet sent to customer):",
          draftingResult,
        ].join("\n");
      }

      // Wait for delegated specialist task started in this turn
      if (
        currentTurnMessages.some(
          (m) =>
            m.role === "tool" &&
            (m.text.includes("Started task verification_specialist") ||
              m.text.includes("Started task response_drafting_specialist")),
        )
      ) {
        return { toolCalls: [{ name: "eve__task_wait", input: {} }] };
      }

      // Step 2: First turn -> decide which real backend tool(s) or specialist to invoke
      const turnStartedWithNoToolCalls = currentTurnMessages.every(
        (m) => m.role === "user",
      );
      if (turnStartedWithNoToolCalls) {
        if (lower.includes("request approval")) {
          const caseMatch = query.match(/CASE-[A-Z0-9-]+/i);
          const caseId = caseMatch ? caseMatch[0].toUpperCase() : "CASE-0001";
          return {
            toolCalls: [
              {
                name: "request_action_approval",
                input: {
                  caseId,
                  actionType: lower.includes("cancel")
                    ? "ORDER_CANCELLATION"
                    : "REFUND_EXECUTION",
                  proposedAction: { requested_from_prompt: query },
                },
              },
            ],
          };
        }

        if (
          toolNames.has("response_drafting_specialist") &&
          shouldDelegateToResponseDrafting(lower)
        ) {
          return {
            toolCalls: [{ name: "response_drafting_specialist", input: { message: query } }],
          };
        }

        if (toolNames.has("verification_specialist") && shouldDelegateToVerification(lower)) {
          return {
            toolCalls: [{ name: "verification_specialist", input: { message: query } }],
          };
        }

        const caseMatch = query.match(/CASE-[A-Z0-9-]+/i);
        if (caseMatch) {
          const ref = caseMatch[0].toUpperCase();
          if (lower.includes("assess")) {
            return { toolCalls: [{ name: "assess_case", input: { caseId: ref } }] };
          }
          if (lower.includes("history") || lower.includes("messages")) {
            return { toolCalls: [{ name: "get_case_history", input: { caseId: ref } }] };
          }
          return { toolCalls: [{ name: "get_case_details", input: { caseId: ref } }] };
        }

        if (lower.includes("arun")) {
          return { toolCalls: [{ name: "get_case_details", input: { caseId: "CASE-0001" } }] };
        }
        if (lower.includes("mohit")) {
          return { toolCalls: [{ name: "get_case_details", input: { caseId: "CASE-0004" } }] };
        }
        if (lower.includes("lakshmi")) {
          return { toolCalls: [{ name: "get_case_details", input: { caseId: "CASE-0003" } }] };
        }
        if (lower.includes("summary") || lower.includes("stats") || lower.includes("counts")) {
          return { toolCalls: [{ name: "get_queue_summary", input: {} }] };
        }

        return { toolCalls: [{ name: "get_priority_queue", input: {} }] };
      }

      // Step 3: Format response strictly from real backend toolResults
      const last = toolResults[toolResults.length - 1];
      const output = asRecord(last?.output);

      if (last?.name === "get_priority_queue") {
        return formatQueueAnalysis(asArray(output.items), query);
      }
      if (last?.name === "get_case_details") {
        return formatCaseDetail(output, query);
      }
      if (last?.name === "get_case_history") {
        const msgs = asArray(output.messages);
        return (
          `Case ${String(output.caseId)} history (${msgs.length} messages): ` +
          msgs
            .map(
              (entry) =>
                `[${String(entry.relationship_type)}] "${String(asRecord(entry.message).raw_text)}"`,
            )
            .join(" | ")
        );
      }
      if (last?.name === "assess_case") {
        const c = asRecord(output.case);
        const a = asRecord(output.assessment);
        return (
          `Assessed ${String(c.case_reference)}: Category ${String(output.category)}, ` +
          `Priority ${String(a.priority)}, Requires human review: ${String(a.requires_human_review)}. ` +
          `Explanation: ${String(a.explanation)}`
        );
      }
      if (last?.name === "request_action_approval") {
        return (
          `Recorded approval request ${String(output.id)} (${String(output.action_type)}) ` +
          `with status ${String(output.status)} for case ${String(output.case_id)}.`
        );
      }
      if (last?.name === "get_queue_summary") {
        return `Queue summary: ${JSON.stringify(output)}`;
      }

      return `Backend result: ${JSON.stringify(output)}`;
    },
  });
}

export async function resolveModelSelectionFromEnv(
  env: NodeJS.ProcessEnv = process.env,
): Promise<DynamicModelResult> {
  const mockFlag = env.QUEUEMIND_USE_MOCK_MODEL?.trim();
  if (mockFlag !== undefined && mockFlag !== "" && mockFlag !== "0" && mockFlag !== "1") {
    throw new Error('Invalid QUEUEMIND_USE_MOCK_MODEL value. Expected "0" or "1".');
  }
  if (env.QUEUEMIND_EVAL_USE_MOCK_MODEL === "1" || mockFlag === "1") {
    return {
      model: createMockDriver(),
      modelContextWindowTokens: 1_000_000,
    };
  }

  const provider = getConfiguredProvider(env);
  const modelId = getConfiguredModelId(provider, env);

  if (provider === "openrouter") {
    const apiKey = env.OPENROUTER_API_KEY?.trim();
    if (!apiKey || isPlaceholder(apiKey)) {
      throw new Error(
        "OPENROUTER_API_KEY must be set to a valid API key when QUEUEMIND_LLM_PROVIDER=openrouter.",
      );
    }

    const contextWindowTokens = getConfiguredContextWindowTokens(modelId, true, env)!;
    const { createOpenRouter } = await import("@openrouter/ai-sdk-provider");
    const openrouter = createOpenRouter({ apiKey });
    const languageModel: EveLanguageModel = openrouter(modelId);

    return {
      model: languageModel,
      modelContextWindowTokens: contextWindowTokens,
    };
  }

  // Explicit Gateway path
  const contextWindowTokens = getConfiguredContextWindowTokens(modelId, false, env);
  if (contextWindowTokens !== undefined) {
    return {
      model: modelId,
      modelContextWindowTokens: contextWindowTokens,
    };
  }
  return modelId;
}

export function createConfigurableModel() {
  return defineDynamic(async () => resolveModelSelectionFromEnv(process.env));
}
