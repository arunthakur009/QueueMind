import crypto from "node:crypto";
import { getConfiguredWebOrigins } from "./config";
import { CSRF_COOKIE_NAME, getCookieValue } from "./session";

export const CSRF_HEADER_NAME = "x-csrf-token";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

export function generateCsrfToken(): string {
  return crypto.randomBytes(32).toString("hex");
}

function timingSafeMatch(left: string, right: string): boolean {
  const leftBuf = Buffer.from(left, "utf8");
  const rightBuf = Buffer.from(right, "utf8");
  if (leftBuf.length !== rightBuf.length || leftBuf.length === 0) {
    return false;
  }
  return crypto.timingSafeEqual(leftBuf, rightBuf);
}

function extractRequestOrigin(request: Request): string | null {
  const origin = request.headers.get("origin");
  if (origin) {
    try {
      return new URL(origin).origin;
    } catch {
      return null;
    }
  }
  const referer = request.headers.get("referer");
  if (referer) {
    try {
      return new URL(referer).origin;
    } catch {
      return null;
    }
  }
  return null;
}

function resolveAllowedOrigins(request: Request): Set<string> {
  const configured = getConfiguredWebOrigins();
  if (configured.length > 0) {
    return new Set(configured);
  }
  const allowed = new Set<string>();
  try {
    allowed.add(new URL(request.url).origin);
  } catch {
    // ignore malformed URL
  }
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  const proto = request.headers.get("x-forwarded-proto") ?? (request.url.startsWith("https:") ? "https" : "http");
  if (host && /^[a-zA-Z0-9.-]+(:\d{1,5})?$/.test(host.trim())) {
    allowed.add(`${proto}://${host.trim()}`);
  }
  return allowed;
}

export interface CsrfValidationResult {
  ok: boolean;
  reason?: string;
}

export function validateCsrfRequest(
  request: Request,
  options: { requireDoubleSubmit?: boolean } = {},
): CsrfValidationResult {
  const method = request.method.toUpperCase();
  if (SAFE_METHODS.has(method)) {
    return { ok: true };
  }

  const candidateOrigin = extractRequestOrigin(request);
  if (!candidateOrigin) {
    return { ok: false, reason: "Missing Origin or Referer header for state-changing request" };
  }
  const allowedOrigins = resolveAllowedOrigins(request);
  if (!allowedOrigins.has(candidateOrigin)) {
    return { ok: false, reason: "Origin is not permitted for state-changing request" };
  }

  if (options.requireDoubleSubmit === false) {
    return { ok: true };
  }

  const cookieToken = getCookieValue(request, CSRF_COOKIE_NAME);
  const headerToken = request.headers.get(CSRF_HEADER_NAME);
  if (!cookieToken || !headerToken || !timingSafeMatch(cookieToken, headerToken.trim())) {
    return { ok: false, reason: "CSRF token missing or invalid" };
  }

  return { ok: true };
}
