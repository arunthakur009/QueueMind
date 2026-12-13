import { defineTool } from "eve/tools";
import { z } from "zod";

import {
  CustomerSentimentSchema,
  DraftPolicyValidationSchema,
  EvidenceReferenceSchema,
  GroundedClaimSchema,
  ResolutionProposalSchema,
  ResponseTypeSchema,
  callBackend,
} from "../lib/backend.ts";

export default defineTool({
  description:
    "Dry-run deterministic backend policy validation on a candidate customer response draft before saving it.",
  inputSchema: z.object({
    caseId: z.string().min(1),
    channel: z.enum(["email", "website_chat", "instagram", "x"]).optional(),
    language: z.string().min(2).max(32).default("en"),
    intentSummary: z.string().min(1).max(1000),
    customerSentiment: CustomerSentimentSchema.default("CONCERNED"),
    responseText: z.string().min(1).max(20000),
    responseType: ResponseTypeSchema,
    evidenceReferences: z.array(EvidenceReferenceSchema).max(50).default([]),
    claims: z.array(GroundedClaimSchema).max(50).default([]),
    resolutionProposal: ResolutionProposalSchema.nullable().optional(),
    safetyEscalation: z.boolean().default(false),
    missingInformation: z.array(z.string()).max(30).default([]),
    confidence: z.number().min(0).max(1).default(0.5),
  }),
  async execute(input, ctx) {
    return await callBackend(
      `/cases/${encodeURIComponent(input.caseId)}/drafts/validate`,
      DraftPolicyValidationSchema,
      {
        method: "POST",
        retryable: true,
        session: ctx.session,
        body: {
          channel: input.channel ?? null,
          language: input.language,
          intent_summary: input.intentSummary,
          customer_sentiment: input.customerSentiment,
          response_text: input.responseText,
          response_type: input.responseType,
          evidence_references: input.evidenceReferences,
          claims: input.claims,
          resolution_proposal: input.resolutionProposal ?? null,
          safety_escalation: input.safetyEscalation,
          missing_information: input.missingInformation,
          confidence: input.confidence,
        },
      },
    );
  },
});
