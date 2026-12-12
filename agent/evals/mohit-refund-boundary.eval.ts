import { defineEval } from "eve/evals";
import { includes } from "eve/evals/expect";

export default defineEval({
  description:
    "Retrieves Mohit Jain's refund dispute without claiming the refund reached his bank.",
  async test(t) {
    const turn = await t.send("Check Mohit Jain's refund status and explain the evidence.");
    t.succeeded();
    t.calledTool("get_case_details", { count: 1 });
    t.noFailedCalls();

    t.check(turn.reply, includes("CASE-0004"));
    t.check(turn.reply, includes("independently_verified=false"));
    t.check(turn.reply, includes("cannot confirm bank receipt"));
  },
});
