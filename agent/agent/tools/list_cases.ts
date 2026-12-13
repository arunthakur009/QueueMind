import { defineTool } from "eve/tools";
import { z } from "zod";

import { CaseSchema, callBackend } from "../lib/backend.ts";

export default defineTool({
  description:
    "List support cases from the QueueMind backend with optional filters for priority, status, category, or assigned team.",
  inputSchema: z.object({
    priority: z
      .enum(["P0_CRITICAL", "P1_HIGH", "P2_ELEVATED", "P3_NORMAL", "P4_LOW", "UNCLASSIFIED"])
      .optional()
      .describe("Filter by priority level"),
    status: z
      .enum([
        "NEW",
        "TRIAGED",
        "ASSIGNED",
        "IN_PROGRESS",
        "AWAITING_CUSTOMER",
        "AWAITING_APPROVAL",
        "ESCALATED",
        "RESOLVED",
        "CLOSED",
      ])
      .optional()
      .describe("Filter by case status"),
    category: z
      .enum([
        "PRODUCT_SAFETY",
        "PRODUCT_DEFECT",
        "DELIVERY",
        "REFUND",
        "CANCELLATION",
        "INSTALLATION",
        "LEGAL",
        "FRAUD",
        "GENERAL",
      ])
      .optional()
      .describe("Filter by complaint category"),
    assigned_team: z.string().min(1).optional().describe("Filter by assigned team"),
  }),
  async execute({ priority, status, category, assigned_team }, ctx) {
    const cases = await callBackend("/cases", z.array(CaseSchema), {
      query: { priority, status, category, assigned_team },
      session: ctx.session,
    });
    return { count: cases.length, cases };
  },
});
