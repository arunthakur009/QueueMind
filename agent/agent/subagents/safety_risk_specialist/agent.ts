import { defineAgent } from "eve";

import { createConfigurableModel } from "../../lib/model";

export default defineAgent({
  description:
    "Safety and Risk Specialist: investigates electrical, fire, physical safety, legal, and suspected fraud signals, summarizes evidence, identifies missing information, and recommends escalation.",
  model: createConfigurableModel(),
  reasoning: "high",
});
