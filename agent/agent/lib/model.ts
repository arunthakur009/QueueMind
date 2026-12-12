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
  const msgs = asArray(detail.messages);
  const assessments = asArray(detail.assessments);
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

function createMockDriver(): EveLanguageModel {
  return mockModel({
    modelId: "queuemind-backend-driver",
    provider: "queuemind-evals",
    respond: ({ lastUserMessage, toolResults }) => {
      const query = lastUserMessage ?? "";
      const lower = query.toLowerCase();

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

      // Step 2: First turn -> decide which real backend tool(s) to invoke
      if (toolResults.length === 0) {
        if (lower.includes("request approval")) {
          const caseMatch = query.match(/CASE-\d{4}/i);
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

        const caseMatch = query.match(/CASE-\d{4}/i);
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
