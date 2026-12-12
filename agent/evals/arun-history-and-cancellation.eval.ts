import { defineEval } from "eve/evals";
import { includes } from "eve/evals/expect";

export default defineEval({
  description:
    "Retrieves Arun Prakash's full chronological history across both messages and recognizes the latest cancellation request.",
  async test(t) {
    const turn = await t.send("Investigate Arun Prakash's full complaint history.");
    t.succeeded();
    t.calledTool("get_case_details", { count: 1 });
    t.noFailedCalls();

    t.check(turn.reply, includes("CASE-0001"));
    t.check(turn.reply, includes("Order #88213 still not delivered"));
    t.check(turn.reply, includes("Forget it. Cancel the order and refund me."));
    t.check(turn.reply, includes("CANCELLATION"));
  },
});
