import { PlaceholderScreen } from "@/components/PlaceholderScreen";

export default function AuditPlaceholderPage() {
  return (
    <PlaceholderScreen
      title="Audit Ledger"
      subtitle="Tamper-evident hash-chained operational audit inspection and integrity verification."
      stageNote="Audit inspection and chain verification remain restricted server-side to ops_lead and admin principals."
      endpointSummary={[
        "GET /api/backend/audit/logs?action=&case_id=&actor_id=&limit=&offset=",
        "GET /api/backend/audit/verify",
        "GET /api/backend/cases/{case_id}/audit",
      ]}
    />
  );
}
