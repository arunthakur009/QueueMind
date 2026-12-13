import { createCaseVerificationTool } from "../../../lib/verification.ts";

export default createCaseVerificationTool(
  "refund",
  "Read-only refund verification lookup comparing customer claims against mock payment executions and company refund records without claiming bank settlement.",
);
