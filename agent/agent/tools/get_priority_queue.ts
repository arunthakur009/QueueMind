import { defineTool } from "eve/tools";
import { z } from "zod";

import { QueueItemResponseSchema, callBackend } from "../lib/backend.ts";

export default defineTool({
  description:
    "Retrieve the prioritised complaint queue sorted by actual risk priority (P0_CRITICAL first, P4_LOW last), including customer names and latest risk assessments.",
  inputSchema: z.object({
    limit: z.number().int().min(1).max(100).optional().describe("Optional maximum number of cases to return"),
  }),
  async execute({ limit }, ctx) {
    const queue = await callBackend("/queue", z.array(QueueItemResponseSchema), {
      session: ctx.session,
    });
    const sliced = limit ? queue.slice(0, limit) : queue;
    return { count: sliced.length, total_in_queue: queue.length, items: sliced };
  },
});
