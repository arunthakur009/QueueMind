import { PlaceholderScreen } from "@/components/PlaceholderScreen";

export default function AssistantPlaceholderPage() {
  return (
    <PlaceholderScreen
      title="QueueMind Eve Assistant"
      subtitle="Interactive streaming operations assistant wired through the same-origin Eve BFF proxy."
      stageNote="Eve React integration (useEveAgent with baseUrl '/api' + X-CSRF-Token) streams NDJSON events over /api/eve/v1/* with the operator's HttpOnly JWT forwarded server-side."
      endpointSummary={[
        "GET /api/eve/v1/health",
        "POST /api/eve/v1/session",
        "GET /api/eve/v1/session/{sessionId}/stream (NDJSON unbuffered pass-through)",
      ]}
    />
  );
}
