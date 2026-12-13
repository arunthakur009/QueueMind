import { defineTool } from "eve/tools";
import { z } from "zod";

import {
  CustomerSentimentSchema,
  EvidenceReferenceSchema,
  GroundedClaimSchema,
  ResolutionProposalSchema,
  ResponseDraftSchema,
  ResponseTypeSchema,
  callBackend,
} from "../lib/backend.ts";

export default defineTool({
  description:
    "Save and deterministically validate an evidence-grounded customer response draft and structured resolution proposal for a case. Routes sensitive replies to human approval and never executes refunds, cancellations, or outbound message sending directly.",
  inputSchema: z.object({
    caseId: z.string().min(1).describe("Case UUID or case_reference (e.g. CASE-0001)"),
    channel: z
      .enum(["email", "website_chat", "instagram", "x"])
      .optional()
      .describe("Target reply channel (defaults to latest inbound message channel)"),
    detectedLanguage: z.string().max(32).optional(),
    language: z.string().min(2).max(32).default("en"),
    intentSummary: z.string().min(1).max(1000),
    customerSentiment: CustomerSentimentSchema.default("CONCERNED"),
    responseText: z.string().min(1).max(20000),
    responseType: ResponseTypeSchema,
    evidenceReferences: z.array(EvidenceReferenceSchema).max(50).default([]),
    claims: z.array(GroundedClaimSchema).max(50).default([]),
    resolutionProposal: ResolutionProposalSchema.nullable().optional(),
    requiresHumanReview: z.boolean().default(true),
    requiresApproval: z.boolean().default(true),
    safetyEscalation: z.boolean().default(false),
    missingInformation: z.array(z.string()).max(30).default([]),
    confidence: z.number().min(0).max(1).default(0.5),
    modelMetadata: z.record(z.string(), z.unknown()).default({}),
  }),
  async execute(input, ctx) {
    return await callBackend(
      `/cases/${encodeURIComponent(input.caseId)}/drafts`,
      ResponseDraftSchema,
      {
        method: "POST",
        retryable: false,
        session: ctx.session,
        body: {
          channel: input.channel ?? null,
          detected_language: input.detectedLanguage ?? null,
          language: input.language,
          intent_summary: input.intentSummary,
          customer_sentiment: input.customerSentiment,
          response_text: input.responseText,
          response_type: input.responseType,
          evidence_references: input.evidenceReferences,
          claims: input.claims,
          resolution_proposal: input.resolutionProposal ?? null,
          requires_human_review: input.requiresHumanReview,
          requires_approval: input.requiresApproval,
          safety_escalation: input.safetyEscalation,
          missing_information: input.missingInformation,
          confidence: input.confidence,
          model_metadata: input.modelMetadata,
          created_by: "response_drafting_specialist",
        },
      },
    );
  },
});
