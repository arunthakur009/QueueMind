import crypto from "node:crypto";
import { NextResponse } from "next/server";
import { getApiBaseUrl, getBackendTimeoutMs } from "@/lib/config";
import { generateCsrfToken, validateCsrfRequest } from "@/lib/csrf";
import { computeCookieMaxAge, setAuthCookies } from "@/lib/session";
import type { FastApiAuthTokenResponse } from "@/lib/types";

export const dynamic = "force-dynamic";

interface LoginPayload {
  username?: unknown;
  password?: unknown;
  tenant_slug?: unknown;
}

export async function POST(request: Request): Promise<NextResponse> {
  const csrf = validateCsrfRequest(request, { requireDoubleSubmit: false });
  if (!csrf.ok) {
    return NextResponse.json(
      { detail: csrf.reason ?? "Origin check failed" },
      { status: 403, headers: { "Cache-Control": "no-store" } },
    );
  }

  let parsedBody: LoginPayload;
  try {
    parsedBody = (await request.json()) as LoginPayload;
  } catch {
    return NextResponse.json(
      { detail: "Invalid JSON login payload" },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }

  const username = typeof parsedBody.username === "string" ? parsedBody.username.trim() : "";
  const password = typeof parsedBody.password === "string" ? parsedBody.password : "";
  const tenantSlug =
    typeof parsedBody.tenant_slug === "string" && parsedBody.tenant_slug.trim().length > 0
      ? parsedBody.tenant_slug.trim()
      : undefined;

  if (!username || !password) {
    return NextResponse.json(
      { detail: "Username and password are required" },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }

  const correlationId = request.headers.get("x-correlation-id")?.trim() || crypto.randomUUID();
  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(`${getApiBaseUrl()}/auth/token`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Correlation-ID": correlationId,
      },
      body: JSON.stringify({
        username,
        password,
        ...(tenantSlug ? { tenant_slug: tenantSlug } : {}),
      }),
      cache: "no-store",
      signal: AbortSignal.timeout(getBackendTimeoutMs()),
    });
  } catch {
    return NextResponse.json(
      { detail: "Authentication backend unavailable" },
      { status: 503, headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId } },
    );
  }

  if (!upstreamResponse.ok) {
    const errBody = (await upstreamResponse.json().catch(() => ({}))) as { detail?: unknown };
    const safeDetail =
      typeof errBody.detail === "string"
        ? errBody.detail
        : upstreamResponse.status === 401
          ? "Invalid username or password"
          : "Authentication failed";
    return NextResponse.json(
      { detail: safeDetail },
      {
        status: upstreamResponse.status,
        headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId },
      },
    );
  }

  const tokenData = (await upstreamResponse.json().catch(() => null)) as FastApiAuthTokenResponse | null;
  if (
    !tokenData ||
    typeof tokenData.access_token !== "string" ||
    !tokenData.access_token ||
    !tokenData.user ||
    typeof tokenData.user.id !== "string"
  ) {
    return NextResponse.json(
      { detail: "Invalid response from authentication backend" },
      { status: 502, headers: { "Cache-Control": "no-store", "X-Correlation-ID": correlationId } },
    );
  }

  const maxAge = computeCookieMaxAge(tokenData.expires_in, tokenData.access_token);
  const csrfToken = generateCsrfToken();

  // Never serialize access_token into the browser response payload
  const response = NextResponse.json(
    {
      authenticated: true,
      user: tokenData.user,
    },
    {
      status: 200,
      headers: {
        "Cache-Control": "no-store",
        "X-Correlation-ID": correlationId,
      },
    },
  );
  setAuthCookies(response, {
    token: tokenData.access_token,
    csrfToken,
    maxAge,
  });
  return response;
}
