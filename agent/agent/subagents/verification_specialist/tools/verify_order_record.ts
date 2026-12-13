import { createCaseVerificationTool } from "../../../lib/verification.ts";

export default createCaseVerificationTool(
  "order",
  "Read-only order and delivery verification lookup comparing customer claims against stored case order references, mock OMS records, and mock order executions.",
);
