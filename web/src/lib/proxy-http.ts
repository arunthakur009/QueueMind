import crypto from "node:crypto";
import { NextResponse } from "next/server";
import { getApiBaseUrl, getBackendTimeoutMs, getEveBaseUrl, getEveTimeoutMs } from "./config";
import { validateCsrfRequest } from "./csrf";
import { matchBackendProxyRoute, matchEveProxyRoute } from "./proxy-allowlist";
import { clearAuthCookies, getCookieValue, isJwtLocallyExpired, SESSION_COOKIE_NAME } from "./session";

const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "cache-control",
  "x-correlation-id",
  "retry-after",
  "x-ratelimit-limit",
  "x-ratelimit-remaining",
  "x-ratelimit-reset",
  "x-eve-session-id",
  "x-eve-stream-format",
  "x-eve-stream-tail-index",
  "x-eve-stream-version",
] as const;

function jsonError(status: number, detail: string, correlationId?: string): NextResponse {
  const headers: Record<string, string> = { "Cache-Control": "no-store" };
  if (correlationId) {
    headers["X-Correlation-ID"] = correlationId;
  }
  return NextResponse.json({ detail }, { status, headers });
}

function getCorrelationId(request: Request): string {
  const incoming = request.headers.get("x-correlation-id")?.trim();
  if (incoming && /^[A-Za-z0-9_.:-]{1,128}$/.test(incoming)) {
    return incoming;
  }
  return crypto.randomUUID();
}

function sanitizeQueryString(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    return parsed.search;
  } catch {
    return "";
  }
}

async function readUpstreamBodyIfPresent(request: Request): Promise<ArrayBuffer | undefined> {
  const method = request.method.toUpperCase();
  if (method === "GET" || method === "HEAD") {
    return undefined;
  }
  const buffer = await request.arrayBuffer();
  return buffer.byteLength > 0 ? buffer : undefined;
}

function copySafeResponseHeaders(upstreamHeaders: Headers, correlationId: string, streaming: boolean): Headers {
  const out = new Headers();
  for (const name of FORWARDED_RESPONSE_HEADERS) {
    const value = upstreamHeaders.get(name);
    if (value) {
      out.set(name, value);
    }
  }
  if (!out.has("x-correlation-id")) {
    out.set("X-Correlation-ID", correlationId);
  }
  if (streaming) {
    out.set("Cache-Control", "no-cache, no-transform");
    out.set("X-Accel-Buffering", "no");
  } else {
    out.set("Cache-Control", "no-store");
  }
  return out;
}

function isAbortTimeoutError(err: unknown): boolean {
  return err instanceof Error && (err.name === "TimeoutError" || err.name === "AbortError");
}

function authenticateCookieSession(
  request: Request,
  correlationId: string,
): { ok: true; token: string } | { ok: false; response: NextResponse } {
  const token = getCookieValue(request, SESSION_COOKIE_NAME);
  if (!token) {
    return {
      ok: false,
      response: jsonError(401, "Authentication required", correlationId),
    };
  }
  if (isJwtLocallyExpired(token)) {
    const res = jsonError(401, "Session has expired", correlationId);
    clearAuthCookies(res);
    return { ok: false, response: res };
  }
  return { ok: true, token };
}

export async function proxyBackendRequest(
  request: Request,
  segments: readonly string[],
): Promise<Response> {
  const correlationId = getCorrelationId(request);
  const auth = authenticateCookieSession(request, correlationId);
  if (!auth.ok) {
    return auth.response;
  }

  const csrf = validateCsrfRequest(request, { requireDoubleSubmit: true });
  if (!csrf.ok) {
    return jsonError(403, csrf.reason ?? "CSRF validation failed", correlationId);
  }

  const route = matchBackendProxyRoute(request.method, request.url, segments);
  if (!route.allowed) {
    return jsonError(route.status, route.detail, correlationId);
  }

  const upstreamUrl = `${getApiBaseUrl()}${route.upstreamPath}${sanitizeQueryString(request.url)}`;
  const forwardHeaders = new Headers({
    Authorization: `Bearer ${auth.token}`,
    "X-Correlation-ID": correlationId,
  });
  const accept = request.headers.get("accept");
  if (accept) {
    forwardHeaders.set("Accept", accept);
  }
  const contentType = request.headers.get("content-type");
  if (contentType) {
    forwardHeaders.set("Content-Type", contentType);
  }
  const idempotencyKey = request.headers.get("idempotency-key");
  if (idempotencyKey && /^[A-Za-z0-9_.:-]{1,128}$/.test(idempotencyKey.trim())) {
    forwardHeaders.set("Idempotency-Key", idempotencyKey.trim());
  }

  const body = await readUpstreamBodyIfPresent(request);
  const combinedSignal = AbortSignal.any([
    request.signal,
    AbortSignal.timeout(getBackendTimeoutMs()),
  ]);

  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(upstreamUrl, {
      method: request.method.toUpperCase(),
      headers: forwardHeaders,
      body,
      cache: "no-store",
      redirect: "manual",
      signal: combinedSignal,
    });
  } catch (err) {
    if (isAbortTimeoutError(err) && !request.signal.aborted) {
      return jsonError(504, "Upstream backend request timed out", correlationId);
    }
    return jsonError(503, "Upstream backend service unavailable", correlationId);
  }

  const responseHeaders = copySafeResponseHeaders(upstreamResponse.headers, correlationId, false);
  const responseBody = await upstreamResponse.arrayBuffer();
  const proxied = new NextResponse(responseBody.byteLength > 0 ? responseBody : null, {
    status: upstreamResponse.status,
    headers: responseHeaders,
  });

  if (upstreamResponse.status === 401) {
    clearAuthCookies(proxied);
  }
  return proxied;
}

export async function proxyEveRequest(
  request: Request,
  segments: readonly string[],
): Promise<Response> {
  const correlationId = getCorrelationId(request);
  const auth = authenticateCookieSession(request, correlationId);
  if (!auth.ok) {
    return auth.response;
  }

  const csrf = validateCsrfRequest(request, { requireDoubleSubmit: true });
  if (!csrf.ok) {
    return jsonError(403, csrf.reason ?? "CSRF validation failed", correlationId);
  }

  const route = matchEveProxyRoute(request.method, request.url, segments);
  if (!route.allowed) {
    return jsonError(route.status, route.detail, correlationId);
  }

  const upstreamUrl = `${getEveBaseUrl()}${route.upstreamPath}${sanitizeQueryString(request.url)}`;
  const forwardHeaders = new Headers({
    Authorization: `Bearer ${auth.token}`,
    "X-Correlation-ID": correlationId,
  });
  const accept = request.headers.get("accept");
  if (accept) {
    forwardHeaders.set("Accept", accept);
  }
  const contentType = request.headers.get("content-type");
  if (contentType) {
    forwardHeaders.set("Content-Type", contentType);
  }
  const lastEventId = request.headers.get("last-event-id");
  if (lastEventId) {
    forwardHeaders.set("Last-Event-ID", lastEventId);
  }

  const body = await readUpstreamBodyIfPresent(request);
  const connectTimeoutMs = getEveTimeoutMs();
  const abortController = new AbortController();
  const onClientAbort = () => abortController.abort();
  request.signal.addEventListener("abort", onClientAbort, { once: true });
  const connectTimer = setTimeout(() => abortController.abort(new DOMException("Timeout", "TimeoutError")), connectTimeoutMs);

  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(upstreamUrl, {
      method: request.method.toUpperCase(),
      headers: forwardHeaders,
      body,
      cache: "no-store",
      redirect: "manual",
      signal: abortController.signal,
    });
  } catch (err) {
    clearTimeout(connectTimer);
    request.signal.removeEventListener("abort", onClientAbort);
    if (isAbortTimeoutError(err) && !request.signal.aborted) {
      return jsonError(504, "Upstream agent request timed out", correlationId);
    }
    return jsonError(503, "Upstream agent service unavailable", correlationId);
  }

  clearTimeout(connectTimer);
  const responseHeaders = copySafeResponseHeaders(
    upstreamResponse.headers,
    correlationId,
    route.streaming,
  );

  if (route.streaming) {
    // Keep upstream stream unbuffered and bound cancellation strictly to request.signal
    if (upstreamResponse.status === 401) {
      const errorRes = jsonError(401, "Session is no longer valid", correlationId);
      clearAuthCookies(errorRes);
      await upstreamResponse.body?.cancel().catch(() => {});
      request.signal.removeEventListener("abort", onClientAbort);
      return errorRes;
    }
    return new Response(upstreamResponse.body, {
      status: upstreamResponse.status,
      headers: responseHeaders,
    });
  }

  request.signal.removeEventListener("abort", onClientAbort);
  const payload = await upstreamResponse.arrayBuffer();
  const nonStreamResponse = new NextResponse(payload.byteLength > 0 ? payload : null, {
    status: upstreamResponse.status,
    headers: responseHeaders,
  });
  if (upstreamResponse.status === 401) {
    clearAuthCookies(nonStreamResponse);
  }
  return nonStreamResponse;
}
