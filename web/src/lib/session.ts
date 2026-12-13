import { NextResponse } from "next/server";
import { isCookieSecure } from "./config";

export const SESSION_COOKIE_NAME = "qm_session";
export const CSRF_COOKIE_NAME = "qm_csrf";

export function parseCookieHeader(header: string | null): Map<string, string> {
  const map = new Map<string, string>();
  if (!header) {
    return map;
  }
  for (const chunk of header.split(";")) {
    const idx = chunk.indexOf("=");
    if (idx <= 0) {
      continue;
    }
    const name = chunk.slice(0, idx).trim();
    const rawValue = chunk.slice(idx + 1).trim();
    if (!name) {
      continue;
    }
    try {
      map.set(name, decodeURIComponent(rawValue));
    } catch {
      map.set(name, rawValue);
    }
  }
  return map;
}

export function getCookieValue(request: Request, name: string): string | null {
  const parsed = parseCookieHeader(request.headers.get("cookie"));
  return parsed.get(name) ?? null;
}

export function peekJwtExpiryEpoch(token: string): number | null {
  const parts = token.split(".");
  if (parts.length !== 3 || !parts[1]) {
    return null;
  }
  try {
    const normalized = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = normalized.padEnd(normalized.length + ((4 - (normalized.length % 4)) % 4), "=");
    const payloadJson = Buffer.from(padded, "base64").toString("utf8");
    const payload = JSON.parse(payloadJson) as { exp?: unknown };
    if (typeof payload.exp !== "number" || !Number.isFinite(payload.exp)) {
      return null;
    }
    return Math.trunc(payload.exp);
  } catch {
    return null;
  }
}

export function isJwtLocallyExpired(token: string, nowEpochSeconds = Math.floor(Date.now() / 1000)): boolean {
  const exp = peekJwtExpiryEpoch(token);
  if (exp === null) {
    return true;
  }
  return exp <= nowEpochSeconds;
}

export function computeCookieMaxAge(expiresInSeconds: number, token: string): number {
  const now = Math.floor(Date.now() / 1000);
  const exp = peekJwtExpiryEpoch(token);
  const tokenRemaining = exp !== null ? Math.max(0, exp - now) : expiresInSeconds;
  const fallbackPositive = Number.isFinite(expiresInSeconds) && expiresInSeconds > 0 ? Math.trunc(expiresInSeconds) : 3600;
  return Math.max(1, Math.min(fallbackPositive, tokenRemaining || fallbackPositive));
}

export function setAuthCookies(
  response: NextResponse,
  params: { token: string; csrfToken: string; maxAge: number },
): void {
  const secure = isCookieSecure();
  response.cookies.set({
    name: SESSION_COOKIE_NAME,
    value: params.token,
    httpOnly: true,
    secure,
    sameSite: "lax",
    path: "/",
    maxAge: params.maxAge,
  });
  response.cookies.set({
    name: CSRF_COOKIE_NAME,
    value: params.csrfToken,
    httpOnly: false,
    secure,
    sameSite: "lax",
    path: "/",
    maxAge: params.maxAge,
  });
}

export function setCsrfCookie(
  response: NextResponse,
  csrfToken: string,
  maxAge?: number,
): void {
  response.cookies.set({
    name: CSRF_COOKIE_NAME,
    value: csrfToken,
    httpOnly: false,
    secure: isCookieSecure(),
    sameSite: "lax",
    path: "/",
    ...(typeof maxAge === "number" ? { maxAge } : {}),
  });
}

export function clearAuthCookies(response: NextResponse): void {
  const secure = isCookieSecure();
  response.cookies.set({
    name: SESSION_COOKIE_NAME,
    value: "",
    httpOnly: true,
    secure,
    sameSite: "lax",
    path: "/",
    maxAge: 0,
    expires: new Date(0),
  });
  response.cookies.set({
    name: CSRF_COOKIE_NAME,
    value: "",
    httpOnly: false,
    secure,
    sameSite: "lax",
    path: "/",
    maxAge: 0,
    expires: new Date(0),
  });
}
