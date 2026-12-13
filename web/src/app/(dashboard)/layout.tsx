import { AppShell } from "@/components/AppShell";
import { requireAuthenticatedOperator } from "@/lib/server-auth";

export const dynamic = "force-dynamic";

export default async function DashboardLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const principal = await requireAuthenticatedOperator();
  return <AppShell principal={principal}>{children}</AppShell>;
}
