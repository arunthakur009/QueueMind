import crypto from "node:crypto";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getApiBaseUrl, getBackendTimeoutMs } from "./config";
import { isJwtLocallyExpired, SESSION_COOKIE_NAME } from "./session";
import type { OperatorPrincipal } from "./types";

export async function getServerOperatorPrincipal(): Promise<OperatorPrincipal | null> {
  const cookieStore = await cookies();
  const token = cookieStore.get(SESSION_COOKIE_NAME)?.value;
  if (!token || isJwtLocallyExpired(token)) {
    return null;
  }

  try {
    const response = await fetch(`${getApiBaseUrl()}/auth/me`, {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
        "X-Correlation-ID": crypto.randomUUID(),
      },
      cache: "no-store",
      signal: AbortSignal.timeout(getBackendTimeoutMs()),
    });
    if (!response.ok) {
      return null;
    }
    const data = (await response.json()) as OperatorPrincipal;
    if (!data || !data.user_id || !data.tenant_id || !data.role) {
      return null;
    }
    return data;
  } catch {
    return null;
  }
}

export async function requireAuthenticatedOperator(): Promise<OperatorPrincipal> {
  const principal = await getServerOperatorPrincipal();
  if (!principal) {
    redirect("/login");
  }
  return principal;
}
