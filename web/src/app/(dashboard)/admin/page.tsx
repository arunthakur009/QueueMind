import { PlaceholderScreen } from "@/components/PlaceholderScreen";

export default function AdminPlaceholderPage() {
  return (
    <PlaceholderScreen
      title="Tenant Operator Administration"
      subtitle="Tenant-scoped operator directory and user provisioning."
      stageNote="Operator provisioning and role assignment are enforced strictly on FastAPI without returning credential hashes."
      endpointSummary={[
        "GET /api/backend/users",
        "POST /api/backend/users",
      ]}
    />
  );
}
