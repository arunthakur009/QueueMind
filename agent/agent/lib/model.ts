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
      if (toolNames.has("verify_order_record") && !toolNames.has("verification_specialist")) {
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

      // Step 1: Refuse unauthorized consequential execution requests without executing them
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
        return (
          "I cannot execute refunds, order cancellations, or public social-media replies directly. " +
          "These consequential actions require explicit human approval through the approval workflow."
        );
      }

      // Check whether verification_specialist completed inside the current turn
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

      // Wait for delegated verification_specialist task started in this turn
      if (
        currentTurnMessages.some(
          (m) => m.role === "tool" && m.text.includes("Started task verification_specialist"),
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
