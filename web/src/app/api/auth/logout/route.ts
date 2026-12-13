import { NextResponse } from "next/server";
import { validateCsrfRequest } from "@/lib/csrf";
import { clearAuthCookies, getCookieValue, SESSION_COOKIE_NAME } from "@/lib/session";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<NextResponse> {
  const hasSession = Boolean(getCookieValue(request, SESSION_COOKIE_NAME));
  const csrf = validateCsrfRequest(request, { requireDoubleSubmit: hasSession });
  if (!csrf.ok) {
    return NextResponse.json(
      { detail: csrf.reason ?? "CSRF validation failed" },
      { status: 403, headers: { "Cache-Control": "no-store" } },
    );
  }

  const response = NextResponse.json(
    { ok: true },
    { status: 200, headers: { "Cache-Control": "no-store" } },
  );
  clearAuthCookies(response);
  return response;
}
