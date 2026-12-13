import { defineTool } from "eve/tools";
import { z } from "zod";

import { AssessCaseResponseSchema, callBackend } from "../lib/backend.ts";

export default defineTool({
  description:
    "Run the deterministic QueueMind Python intelligence engine on a case to compute and persist category, priority, risk signals, evidence, and explanation.",
  inputSchema: z.object({
    caseId: z.string().min(1).describe("Case UUID or human-readable case_reference (e.g. CASE-0003)"),
  }),
  async execute({ caseId }, ctx) {
    return await callBackend(
      `/cases/${encodeURIComponent(caseId)}/assess`,
      AssessCaseResponseSchema,
      { method: "POST", retryable: true, session: ctx.session },
    );
  },
});
