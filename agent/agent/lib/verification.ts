import { defineTool } from "eve/tools";
import { z } from "zod";

import { VerificationFindingSchema, callBackend } from "./backend.ts";

export function createCaseVerificationTool(
  domainPath: "order" | "refund" | "installation" | "service-history",
  description: string,
) {
  return defineTool({
    description,
    inputSchema: z.object({
      caseId: z
        .string()
        .min(1)
        .describe("Case UUID or human-readable case_reference (e.g. CASE-0001)"),
    }),
    async execute({ caseId }, ctx) {
      return await callBackend(
        `/cases/${encodeURIComponent(caseId)}/verification/${domainPath}`,
        VerificationFindingSchema,
        { session: ctx.session },
      );
    },
  });
}
