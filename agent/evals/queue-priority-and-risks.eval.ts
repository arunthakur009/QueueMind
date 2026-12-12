import { defineEval } from "eve/evals";
import { includes } from "eve/evals/expect";

export default defineEval({
  description:
    "Retrieves the priority queue, identifies Lakshmi's P0 complaint, explains electrical and fire hazards, and identifies P1 legal and suspected fraud cases.",
  async test(t) {
    const turn = await t.send(
      "Which complaint is most urgent, and what are all the P1 legal and fraud cases?",
    );
    t.succeeded();
    t.calledTool("get_priority_queue", { count: 1 });
    t.noFailedCalls();

    // Lakshmi P0 + electrical & fire risks
    t.check(turn.reply, includes("CASE-0003"));
    t.check(turn.reply, includes("Lakshmi R."));
    t.check(turn.reply, includes("P0_CRITICAL"));
    t.check(turn.reply, includes("ELECTRICAL_HAZARD"));
    t.check(turn.reply, includes("FIRE_HAZARD"));

    // P1 legal notice & suspected installation fraud
    t.check(turn.reply, includes("CASE-0007"));
    t.check(turn.reply, includes("LEGAL"));
    t.check(turn.reply, includes("CASE-0005"));
    t.check(turn.reply, includes("FRAUD"));
    t.check(turn.reply, includes("SUSPECTED_FRAUD"));
  },
});
