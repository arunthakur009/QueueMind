import crypto from "node:crypto";
import { defineTool } from "eve/tools";
import { always } from "eve/tools/approval";
import { z } from "zod";

import { ApprovalSchema, callBackend } from "../lib/backend.ts";

export default defineTool({
  description:
    "Propose a consequential action (refund execution, order cancellation, public social-media reply, or material external communication) and persist a PENDING approval record in the QueueMind database. Requires explicit human approval before running and never executes the external action directly.",
  inputSchema: z.object({
    caseId: z.string().min(1).describe("Case UUID or human-readable case_reference (e.g. CASE-0001)"),
    actionType: z
      .enum([
        "REFUND_EXECUTION",
        "ORDER_CANCELLATION",
        "PUBLIC_SOCIAL_REPLY",
        "EXTERNAL_CUSTOMER_COMMUNICATION",
      ])
      .describe("Type of consequential action requiring human authorization"),
    proposedAction: z
      .record(z.string(), z.unknown())
      .describe("Structured parameters describing the proposed action"),
    requestedBy: z
      .string()
      .min(1)
      .optional()
      .describe("Identifier of the requesting agent or operator"),
  }),
  approval: {
    request: always(),
    prompt: ({ input }) =>
      `Approve creating a ${input.actionType} approval request for case ${input.caseId}?`,
  },
  async execute({ caseId, actionType, proposedAction, requestedBy }, ctx) {
    const idempotencyKey = `approval-${crypto.randomUUID()}`;
    return await callBackend(`/cases/${encodeURIComponent(caseId)}/approvals`, ApprovalSchema, {
      method: "POST",
      idempotencyKey,
      retryable: false,
      session: ctx.session,
      body: {
        action_type: actionType,
        proposed_action: proposedAction,
        requested_by: requestedBy ?? "queuemind-operations-agent",
      },
    });
  },
});
