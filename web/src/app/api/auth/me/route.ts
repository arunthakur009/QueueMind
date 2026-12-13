import crypto from "node:crypto";
import { NextResponse } from "next/server";
import { getApiBaseUrl, getBackendTimeoutMs } from "@/lib/config";
import { generateCsrfToken } from "@/lib/csrf";
import {
  clearAuthCookies,
  CSRF_COOKIE_NAME,
  getCookieValue,
  isJwtLocallyExpired,
  SESSION_COOKIE_NAME,
  setCsrfCookie,
} from "@/lib/session";
import type { OperatorPrincipal } from "@/lib/types";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<NextResponse> {
  const correlationId = request.headers.get("x-correlation-id")?.trim() || crypto.randomUUID();
  const token = getCookieValue(request, SESSION_COOKIE_NAME);
  if (!token) {
    return NextResponse.json(
      { detail: "Not authenticated" },
      { status: 401, headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId } },
    );
  }

  if (isJwtLocallyExpired(token)) {
    const expiredRes = NextResponse.json(
      { detail: "Session expired" },
      { status: 401, headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId } },
    );
    clearAuthCookies(expiredRes);
    return expiredRes;
  }

  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(`${getApiBaseUrl()}/auth/me`, {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
        "X-Correlation-ID": correlationId,
      },
      cache: "no-store",
      signal: AbortSignal.timeout(getBackendTimeoutMs()),
    });
  } catch {
    return NextResponse.json(
      { detail: "Authentication backend unavailable" },
      { status: 503, headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId } },
    );
  }

  if (upstreamResponse.status === 401) {
    const invalidRes = NextResponse.json(
      { detail: "Session invalid or expired" },
      { status: 401, headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId } },
    );
    clearAuthCookies(invalidRes);
    return invalidRes;
  }

  if (!upstreamResponse.ok) {
    return NextResponse.json(
      { detail: "Unable to verify operator session" },
      {
        status: upstreamResponse.status,
        headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId },
      },
    );
  }

  const principal = (await upstreamResponse.json().catch(() => null)) as OperatorPrincipal | null;
  if (!principal || !principal.user_id || !principal.tenant_id || !principal.role) {
    return NextResponse.json(
      { detail: "Invalid principal response from authentication backend" },
      { status: 502, headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId } },
    );
  }

  const response = NextResponse.json(
    {
      authenticated: true,
      principal,
    },
    {
      status: 200,
      headers: {
        "Cache-Control": "no-store",
        "X-Correlation-ID": correlationId,
      },
    },
  );
  if (!getCookieValue(request, CSRF_COOKIE_NAME)) {
    setCsrfCookie(response, generateCsrfToken());
  }
  return response;
}
