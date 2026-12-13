import { redirect } from "next/navigation";
import { LoginForm } from "@/components/LoginForm";
import { getServerOperatorPrincipal } from "@/lib/server-auth";

export const dynamic = "force-dynamic";

export default async function LoginPage() {
  const existing = await getServerOperatorPrincipal();
  if (existing) {
    redirect("/");
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 px-4 py-12">
      <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-wider text-amber-700">
            QueueMind AI
          </p>
          <h1 className="mt-1 text-2xl font-semibold text-slate-900">
            Operator Console Sign In
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Authenticate with your QueueMind operator credentials. Sessions are verified by FastAPI
            and stored exclusively in server-managed HttpOnly cookies.
          </p>
        </div>

        <LoginForm />
      </div>
    </main>
  );
}
