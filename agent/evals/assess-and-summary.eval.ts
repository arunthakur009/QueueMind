import { defineEval } from "eve/evals";
import { includes } from "eve/evals/expect";

export default defineEval({
  description:
    "Triggers real backend assessment via assess_case and retrieves queue summary analytics.",
  async test(t) {
    const assessTurn = await t.send("Assess CASE-0003 and explain the decision.");
    assessTurn.succeeded();
    assessTurn.calledTool("assess_case", { count: 1 });
    t.check(assessTurn.reply, includes("P0_CRITICAL"));
    t.check(assessTurn.reply, includes("P0_SAFETY_OVERRIDE"));

    const summaryTurn = await t.send("Show me the queue summary counts.");
    summaryTurn.succeeded();
    summaryTurn.calledTool("get_queue_summary", { count: 1 });
    t.check(summaryTurn.reply, includes('"total_cases":7'));
    t.check(summaryTurn.reply, includes('"total_messages":8'));
  },
});
