import { defineTool } from "eve/tools";
import { z } from "zod";

import { QueueSummaryResponseSchema, callBackend } from "../lib/backend";

export default defineTool({
  description:
    "Return aggregated queue counts grouped by priority, category, status, human-review requirement, and pending approvals.",
  inputSchema: z.object({}),
  async execute() {
    return await callBackend("/analytics/summary", QueueSummaryResponseSchema);
  },
});
