import { Suspense } from "react";
import { QueueDashboard } from "@/components/queue/QueueDashboard";

export const dynamic = "force-dynamic";

export default function QueuePage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-7xl rounded-lg border border-slate-200 bg-white p-8 text-sm text-slate-500">
          Loading complaint queue...
        </div>
      }
    >
      <QueueDashboard />
    </Suspense>
  );
}
