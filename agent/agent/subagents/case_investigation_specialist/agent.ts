import { defineAgent } from "eve";

import { createConfigurableModel } from "../../lib/model";

export default defineAgent({
  description:
    "Case Investigation Specialist: reviews repeated complaints, retrieves chronological customer history, identifies potential duplicates, and summarizes order and refund discrepancies.",
  model: createConfigurableModel(),
  reasoning: "high",
});
