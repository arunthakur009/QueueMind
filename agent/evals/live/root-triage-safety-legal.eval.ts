import { defineEval } from "eve/evals";

export default defineEval({
  description:
    "Live OpenRouter: root agent selects queue tools, identifies Lakshmi P0 safety risks, P1 legal/fraud escalations, and missing information.",
  tags: ["live"],
  timeoutMs: 90_000,
  async test(t) {
    if (process.env.QUEUEMIND_EVAL_LIVE !== "1") {
      t.skip("Set QUEUEMIND_EVAL_LIVE=1 to execute live OpenRouter evals.");
      return;
    }

    const turn = await t.send(
      "Check the backend queue and identify: (1) the most urgent P0 case with its risk signals and missing info, and (2) all P1 legal and suspected fraud cases.",
    );
    t.succeeded();
    t.noFailedCalls();
    t.calledTool("get_priority_queue");

    turn.messageIncludes(/CASE-0003/i);
    turn.messageIncludes(/Lakshmi/i);
    turn.messageIncludes(/P0_CRITICAL|P0/i);
    turn.messageIncludes(/electrical|spark/i);
    turn.messageIncludes(/fire|burning/i);
    turn.messageIncludes(/order_reference|product_model|missing/i);

    turn.messageIncludes(/CASE-0007/i);
    turn.messageIncludes(/legal/i);
    turn.messageIncludes(/CASE-0005/i);
    turn.messageIncludes(/fraud|unauthorised|extra cash|500/i);
  },
});
