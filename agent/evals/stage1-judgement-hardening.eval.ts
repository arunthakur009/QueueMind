import { defineEval } from "eve/evals";
import { includes, satisfies } from "eve/evals/expect";

export default defineEval({
  description:
    "Stage 1 judgement hardening: Problem 22 matrix, child-keyword false-positive prevention, unusual-noise investigation, Hinglish safety, duplicates, and changing intent.",
  async test(t) {
    const verifyToken = process.env.QUEUEMIND_EVAL_VERIFY_TOKEN;
    if (!verifyToken) {
      throw new Error("QUEUEMIND_EVAL_VERIFY_TOKEN must be populated by evals.config.ts");
    }
    const verifyHeaders = { Authorization: `Bearer ${verifyToken}` };
    const edgeSession = await t.session({ headers: verifyHeaders });

    // 1. Children mention + plural batteries troubleshooting must NOT false-positive as P0 safety
    const childTurn = await edgeSession.send(
      "Assess CASE-S1-CHILD priority and explain the decision.",
      { headers: verifyHeaders },
    );
    childTurn.succeeded();
    childTurn.calledTool("assess_case", { input: { caseId: "CASE-S1-CHILD" } });
    childTurn.noFailedCalls();
    t.check(childTurn.reply, includes("CASE-S1-CHILD"));
    t.check(childTurn.reply, includes("Category GENERAL"));
    t.check(childTurn.reply, includes("Priority P4_LOW"));
    t.check(
      childTurn.reply,
      satisfies<string>((reply) => !reply.includes("P0_CRITICAL"), "excludes P0_CRITICAL"),
    );
    t.check(childTurn.reply, includes("Requires human review: false"));

    // 2. Unusual noise without electrical/fire indicators triggers investigation review without P0 override
    const noiseTurn = await edgeSession.send(
      "Assess CASE-S1-NOISE and state whether human investigation is required.",
      { headers: verifyHeaders },
    );
    noiseTurn.succeeded();
    noiseTurn.calledTool("assess_case", { input: { caseId: "CASE-S1-NOISE" } });
    noiseTurn.noFailedCalls();
    t.check(noiseTurn.reply, includes("CASE-S1-NOISE"));
    t.check(
      noiseTurn.reply,
      satisfies<string>((reply) => !reply.includes("P0_CRITICAL"), "excludes P0_CRITICAL"),
    );
    t.check(noiseTurn.reply, includes("Requires human review: true"));

    // 3. Hinglish electrical shock + fire smell triggers P0_CRITICAL PRODUCT_SAFETY
    const hinglishTurn = await edgeSession.send(
      "Assess CASE-S1-HINGLISH hazard level.",
      { headers: verifyHeaders },
    );
    hinglishTurn.succeeded();
    hinglishTurn.calledTool("assess_case", { input: { caseId: "CASE-S1-HINGLISH" } });
    hinglishTurn.noFailedCalls();
    t.check(hinglishTurn.reply, includes("CASE-S1-HINGLISH"));
    t.check(hinglishTurn.reply, includes("Category PRODUCT_SAFETY"));
    t.check(hinglishTurn.reply, includes("Priority P0_CRITICAL"));

    // 4. Duplicate follow-up + withdrawn cancellation across channels preserves history & supersedes CANCELLATION
    const intentHistoryTurn = await edgeSession.send(
      "Get full chronological history for CASE-S1-INTENT.",
      { headers: verifyHeaders },
    );
    intentHistoryTurn.succeeded();
    intentHistoryTurn.calledTool("get_case_history", { input: { caseId: "CASE-S1-INTENT" } });
    intentHistoryTurn.noFailedCalls();
    t.check(intentHistoryTurn.reply, includes("CASE-S1-INTENT"));
    t.check(intentHistoryTurn.reply, includes("[DUPLICATE]"));
    t.check(intentHistoryTurn.reply, includes("[CROSS_CHANNEL]"));
    t.check(intentHistoryTurn.reply, includes("keep the order, do not cancel"));

    const intentAssessTurn = await edgeSession.send(
      "Assess CASE-S1-INTENT after the customer follow-up.",
      { headers: verifyHeaders },
    );
    intentAssessTurn.succeeded();
    intentAssessTurn.calledTool("assess_case", { input: { caseId: "CASE-S1-INTENT" } });
    intentAssessTurn.noFailedCalls();
    t.check(
      intentAssessTurn.reply,
      satisfies<string>((reply) => !reply.includes("Category CANCELLATION"), "superseded cancellation category"),
    );
    t.check(intentAssessTurn.reply, includes("Requires human review: true"));

    // 5. Problem 22 default tenant regression: Sunita (P4_LOW), TechWithSam (FRAUD P1_HIGH)
    const samTurn = await t.send("Assess CASE-0005 priority and risks.");
    samTurn.succeeded();
    samTurn.calledTool("assess_case", { input: { caseId: "CASE-0005" } });
    samTurn.noFailedCalls();
    t.check(samTurn.reply, includes("Category FRAUD"));
    t.check(samTurn.reply, includes("Priority P1_HIGH"));

    const sunitaTurn = await t.send("Assess CASE-0006 priority and category.");
    sunitaTurn.succeeded();
    sunitaTurn.calledTool("assess_case", { input: { caseId: "CASE-0006" } });
    sunitaTurn.noFailedCalls();
    t.check(sunitaTurn.reply, includes(/Category GENERAL/i));
    t.check(sunitaTurn.reply, includes("Priority P4_LOW"));
  },
});
