import { PlaceholderScreen } from "@/components/PlaceholderScreen";

export default function ApprovalsPlaceholderPage() {
  return (
    <PlaceholderScreen
      title="Approvals Inbox"
      subtitle="Human-in-the-loop review queue for consequential refunds, cancellations, and external communications."
      stageNote="Manager/Ops/Admin authorization is enforced server-side by FastAPI on all decision and execution endpoints."
      endpointSummary={[
        "GET /api/backend/approvals?status=&limit=&offset=",
        "POST /api/backend/approvals/{approval_id}/decision",
        "POST /api/backend/approvals/{approval_id}/execute",
      ]}
    />
  );
}
