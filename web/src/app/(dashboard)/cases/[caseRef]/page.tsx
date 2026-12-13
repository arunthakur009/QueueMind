import { Suspense } from "react";
import { CaseWorkspace } from "@/components/cases/CaseWorkspace";
import { CaseWorkspaceSkeleton } from "@/components/cases/CaseWorkspaceSkeleton";

export const dynamic = "force-dynamic";

interface CasePageProps {
  params: Promise<{ caseRef: string }>;
}

export default async function CaseDetailPage({ params }: CasePageProps) {
  const { caseRef } = await params;
  const decodedRef = decodeURIComponent(caseRef);

  return (
    <Suspense fallback={<CaseWorkspaceSkeleton />}>
      <CaseWorkspace caseRef={decodedRef} />
    </Suspense>
  );
}
