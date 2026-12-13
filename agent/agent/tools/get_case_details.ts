import { defineTool } from "eve/tools";
import { z } from "zod";

import { CaseDetailResponseSchema, callBackend } from "../lib/backend.ts";

export default defineTool({
  description:
    "Retrieve full case details including customer record, chronological complaint messages, risk assessments, and approval history. Accepts a UUID or case reference such as CASE-0001.",
  inputSchema: z.object({
    caseId: z.string().min(1).describe("Case UUID or human-readable case_reference (e.g. CASE-0001)"),
  }),
  async execute({ caseId }, ctx) {
    return await callBackend(`/cases/${encodeURIComponent(caseId)}`, CaseDetailResponseSchema, {
      session: ctx.session,
    });
  },
});
