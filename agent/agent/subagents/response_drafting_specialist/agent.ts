import { defineAgent } from "eve";

import { createConfigurableModel } from "../../lib/model.ts";

export default defineAgent({
  description:
    "Response Drafting Specialist: generates evidence-grounded, multilingual customer response drafts and structured non-executing resolution proposals using retrieved case details, verification findings, and safety/risk assessments, persists validated drafts via save_response_draft, and routes sensitive replies into human approval without fabricating evidence or executing external actions.",
  model: createConfigurableModel(),
  reasoning: "high",
});
