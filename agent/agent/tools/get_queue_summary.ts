import { defineTool } from "eve/tools";
import { z } from "zod";

import { QueueSummaryResponseSchema, callBackend } from "../lib/backend.ts";

export default defineTool({
  description:
    "Return aggregated queue counts grouped by priority, category, status, human-review requirement, and pending approvals.",
  inputSchema: z.object({}),
  async execute(_input, ctx) {
    return await callBackend("/analytics/summary", QueueSummaryResponseSchema, {
      session: ctx.session,
    });
  },
});
