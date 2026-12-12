import { defineAgent } from "eve";

import { createConfigurableModel } from "./lib/model";

export default defineAgent({
  model: createConfigurableModel(),
  reasoning: "high",
  approval: ({ toolName }) => {
    if (toolName === "request_action_approval") {
      return "user-approval";
    }
    return undefined;
  },
});
