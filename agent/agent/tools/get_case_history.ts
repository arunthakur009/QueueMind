import { defineTool } from "eve/tools";
import { z } from "zod";

import { CaseMessageDetailSchema, callBackend } from "../lib/backend.ts";

export default defineTool({
  description:
    "Retrieve all consolidated cross-channel complaint messages for a case in chronological order, preserving historical requests and follow-ups.",
  inputSchema: z.object({
    caseId: z.string().min(1).describe("Case UUID or human-readable case_reference (e.g. CASE-0001)"),
  }),
  async execute({ caseId }, ctx) {
    const messages = await callBackend(
      `/cases/${encodeURIComponent(caseId)}/messages`,
      z.array(CaseMessageDetailSchema),
      { session: ctx.session },
    );
    return { caseId, message_count: messages.length, messages };
  },
});
