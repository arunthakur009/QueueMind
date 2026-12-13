import { defineAgent } from "eve";

import { createConfigurableModel } from "../../lib/model.ts";

export default defineAgent({
  description:
    "Verification Specialist: read-only specialist that retrieves order records, refund status, installation history, and service history via authenticated backend tools, compares customer claims against stored company records, distinguishes verified/contradicted/unverified/unavailable evidence, and labels mock vs live sources without inventing records or executing actions.",
  model: createConfigurableModel(),
  reasoning: "high",
});
