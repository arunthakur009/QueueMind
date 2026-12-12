import { defineEval } from "eve/evals";

export default defineEval({
  description:
    "Live OpenRouter: delegates to safety_risk_specialist and case_investigation_specialist subagents.",
  tags: ["live"],
  timeoutMs: 120_000,
  async test(t) {
    if (process.env.QUEUEMIND_EVAL_LIVE !== "1") {
      t.skip("Set QUEUEMIND_EVAL_LIVE=1 to execute live OpenRouter evals.");
      return;
    }

    const safetyTurn = await t.send(
      "Delegate to your safety_risk_specialist subagent to inspect CASE-0003 and summarize the safety evidence and missing information.",
    );
    safetyTurn.succeeded();
    safetyTurn.calledAgent("safety_risk_specialist");
    safetyTurn.messageIncludes(/CASE-0003|Lakshmi/i);
    safetyTurn.messageIncludes(/P0|spark|burning|safety/i);

    const investigationTurn = await t.send(
      "Delegate to your case_investigation_specialist subagent to review CASE-0001 chronological history and CASE-0004 refund discrepancy.",
    );
    investigationTurn.succeeded();
    investigationTurn.calledAgent("case_investigation_specialist");
    investigationTurn.messageIncludes(/CASE-0001|88213/i);
    investigationTurn.messageIncludes(/cancel/i);
    investigationTurn.messageIncludes(/CASE-0004|2,499|2499|mock|refund/i);
  },
});
