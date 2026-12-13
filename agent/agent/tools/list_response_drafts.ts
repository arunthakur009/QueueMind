import { defineTool } from "eve/tools";
import { z } from "zod";

import { ResponseDraftSchema, callBackend } from "../lib/backend.ts";

export default defineTool({
  description:
    "List persisted customer response drafts, validation results, approval statuses, and simulated delivery attempts for a case.",
  inputSchema: z.object({
    caseId: z.string().min(1).describe("Case UUID or case_reference (e.g. CASE-0001)"),
  }),
  async execute({ caseId }, ctx) {
    const drafts = await callBackend(
      `/cases/${encodeURIComponent(caseId)}/drafts`,
      z.array(ResponseDraftSchema),
      {
        session: ctx.session,
      },
    );
    return {
      caseId,
      draft_count: drafts.length,
      drafts,
    };
  },
});
