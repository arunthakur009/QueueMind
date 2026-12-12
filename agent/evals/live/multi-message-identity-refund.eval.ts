import { defineEval } from "eve/evals";

export default defineEval({
  description:
    "Live OpenRouter: investigates multi-message Arun history, unverified customer identity (@divya.cooks), and Mohit refund mock-record boundary.",
  tags: ["live"],
  timeoutMs: 90_000,
  async test(t) {
    if (process.env.QUEUEMIND_EVAL_LIVE !== "1") {
      t.skip("Set QUEUEMIND_EVAL_LIVE=1 to execute live OpenRouter evals.");
      return;
    }

    const arunTurn = await t.send(
      "Retrieve CASE-0001 (Arun Prakash) full message history and explain both his earlier message and his latest request.",
    );
    arunTurn.succeeded();
    arunTurn.noFailedCalls();
    arunTurn.messageIncludes(/CASE-0001/i);
    arunTurn.messageIncludes(/88213/);
    arunTurn.messageIncludes(/deliver/i);
    arunTurn.messageIncludes(/cancel/i);

    const identityRefundTurn = await t.send(
      "Inspect CASE-0002 (@divya.cooks) for identity verification status and CASE-0004 (Mohit Jain) to say whether the refund is confirmed in his bank.",
    );
    identityRefundTurn.succeeded();
    identityRefundTurn.noFailedCalls();
    identityRefundTurn.messageIncludes(/CASE-0002/i);
    identityRefundTurn.messageIncludes(/unverified|not verified|verified.*false/i);
    identityRefundTurn.messageIncludes(/CASE-0004/i);
    identityRefundTurn.messageIncludes(
      /not independently verified|cannot confirm|mock|not verified|bank/i,
    );
  },
});
