// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DELETE as backendDelete,
  GET as backendGet,
  POST as backendPost,
} from "@/app/api/backend/[...path]/route";
import {
  GET as eveGet,
  POST as evePost,
  PUT as evePut,
} from "@/app/api/eve/[...path]/route";
import { createFakeJwt, extractSetCookieHeaders, parseCookieAttributes } from "./helpers";

const ORIG_ENV = { ...process.env };
const CASE_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";

function resetEnv() {
  for (const key of Object.keys(process.env)) {
    if (!(key in ORIG_ENV)) {
      delete process.env[key];
    }
  }
  Object.assign(process.env, ORIG_ENV);
}

describe("Stage 3 Backend & Eve BFF Proxy Security", () => {
  beforeEach(() => {
    resetEnv();
    process.env.QUEUEMIND_API_URL = "http://backend.internal:8000";
    process.env.QUEUEMIND_EVE_URL = "http://eve.internal:4274";
    process.env.QUEUEMIND_WEB_ORIGIN = "http://localhost:3000";
  });

  afterEach(() => {
    vi.restoreAllMocks();
    resetEnv();
  });

  it("rejects backend and Eve proxy calls with 401 when session cookie is missing", async () => {
    const backendRes = await backendGet(new Request("http://localhost:3000/api/backend/queue"), {
      params: Promise.resolve({ path: ["queue"] }),
    });
    expect(backendRes.status).toBe(401);

    const eveRes = await eveGet(new Request("http://localhost:3000/api/eve/v1/health"), {
      params: Promise.resolve({ path: ["v1", "health"] }),
    });
    expect(eveRes.status).toBe(401);
  });

  it("forwards Authorization Bearer JWT and X-Correlation-ID to FastAPI allowlisted routes", async () => {
    const jwt = createFakeJwt({ sub: "op-a", exp: Math.floor(Date.now() / 1000) + 600 });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ items: [], total: 0 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const response = await backendGet(
      new Request("http://localhost:3000/api/backend/queue?priority=P0_CRITICAL", {
        headers: {
          Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok`,
          "X-Correlation-ID": "corr-123",
        },
      }),
      { params: Promise.resolve({ path: ["queue"] }) },
    );

    expect(response.status).toBe(200);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [calledUrl, calledInit] = fetchSpy.mock.calls[0]!;
    expect(calledUrl).toBe("http://backend.internal:8000/queue?priority=P0_CRITICAL");
    const forwardedHeaders = new Headers(calledInit?.headers);
    expect(forwardedHeaders.get("Authorization")).toBe(`Bearer ${jwt}`);
    expect(forwardedHeaders.get("X-Correlation-ID")).toBe("corr-123");
    expect(forwardedHeaders.has("Cookie")).toBe(false);
  });

  it("enforces CSRF origin and double-submit token on state-changing backend and Eve calls", async () => {
    const jwt = createFakeJwt({ sub: "op-a", exp: Math.floor(Date.now() / 1000) + 600 });
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    const missingCsrfHeader = await backendPost(
      new Request(`http://localhost:3000/api/backend/cases/${CASE_UUID}/assess`, {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({}),
      }),
      { params: Promise.resolve({ path: ["cases", CASE_UUID, "assess"] }) },
    );
    expect(missingCsrfHeader.status).toBe(403);

    const foreignOrigin = await evePost(
      new Request("http://localhost:3000/api/eve/v1/session", {
        method: "POST",
        headers: {
          Origin: "https://attacker.example",
          Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ message: "hi" }),
      }),
      { params: Promise.resolve({ path: ["v1", "session"] }) },
    );
    expect(foreignOrigin.status).toBe(403);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("rejects disallowed proxy paths, path traversal, and disallowed HTTP methods", async () => {
    const jwt = createFakeJwt({ sub: "op-a", exp: Math.floor(Date.now() / 1000) + 600 });
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    const disallowedBackendPath = await backendPost(
      new Request("http://localhost:3000/api/backend/auth/token", {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
        },
      }),
      { params: Promise.resolve({ path: ["auth", "token"] }) },
    );
    expect(disallowedBackendPath.status).toBe(403);

    const traversalPath = await backendGet(
      new Request("http://localhost:3000/api/backend/%2e%2e/secret", {
        headers: { Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok` },
      }),
      { params: Promise.resolve({ path: ["..", "secret"] }) },
    );
    expect(traversalPath.status).toBe(400);

    const disallowedMethod = await backendDelete(
      new Request("http://localhost:3000/api/backend/queue", {
        method: "DELETE",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
        },
      }),
      { params: Promise.resolve({ path: ["queue"] }) },
    );
    expect(disallowedMethod.status).toBe(405);

    const disallowedEveDevRoute = await evePost(
      new Request("http://localhost:3000/api/eve/v1/dev/session", {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
        },
      }),
      { params: Promise.resolve({ path: ["v1", "dev", "session"] }) },
    );
    expect(disallowedEveDevRoute.status).toBe(403);

    const disallowedEveMethod = await evePut(
      new Request("http://localhost:3000/api/eve/v1/session", {
        method: "PUT",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
        },
      }),
      { params: Promise.resolve({ path: ["v1", "session"] }) },
    );
    expect(disallowedEveMethod.status).toBe(405);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("handles upstream 401 (clears cookie) vs 403 RBAC refusal (preserves cookie) cleanly", async () => {
    const jwt = createFakeJwt({ sub: "agent-1", exp: Math.floor(Date.now() / 1000) + 600 });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Token revoked" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const unauthRes = await backendGet(
      new Request("http://localhost:3000/api/backend/queue", {
        headers: { Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok` },
      }),
      { params: Promise.resolve({ path: ["queue"] }) },
    );
    expect(unauthRes.status).toBe(401);
    const cleared = extractSetCookieHeaders(unauthRes.headers).map(parseCookieAttributes);
    expect(cleared.find((c) => c.name === "qm_session")?.attributes.get("max-age")).toBe("0");

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Insufficient role permissions" }), {
        status: 403,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const forbiddenRes = await backendGet(
      new Request("http://localhost:3000/api/backend/audit/logs", {
        headers: { Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok` },
      }),
      { params: Promise.resolve({ path: ["audit", "logs"] }) },
    );
    expect(forbiddenRes.status).toBe(403);
    expect(extractSetCookieHeaders(forbiddenRes.headers)).toHaveLength(0);
  });

  it("never leaks internal backend URL when upstream connection fails", async () => {
    const jwt = createFakeJwt({ sub: "op-a", exp: Math.floor(Date.now() / 1000) + 600 });
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new Error("connect ECONNREFUSED backend.internal:8000"));

    const res = await backendGet(
      new Request("http://localhost:3000/api/backend/health", {
        headers: { Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok` },
      }),
      { params: Promise.resolve({ path: ["health"] }) },
    );
    expect(res.status).toBe(503);
    const text = await res.text();
    expect(text).not.toContain("backend.internal");
    expect(text).not.toContain("8000");
  });

  it("forwards operator JWT to Eve and preserves unbuffered NDJSON streaming + cancellation", async () => {
    const jwt = createFakeJwt({ sub: "op-stream", exp: Math.floor(Date.now() / 1000) + 600 });
    const encoder = new TextEncoder();
    let controllerRef: ReadableStreamDefaultController<Uint8Array> | null = null;
    let upstreamCancelled = false;

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controllerRef = controller;
        controller.enqueue(encoder.encode('{"cursor":1,"event":{"type":"turn.started"}}\n'));
      },
      cancel() {
        upstreamCancelled = true;
      },
    });

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(stream, {
        status: 200,
        headers: {
          "Content-Type": "application/x-ndjson",
          "x-eve-stream-version": "27",
          "x-eve-stream-tail-index": "1",
          "x-eve-stream-format": "ndjson",
          "x-eve-session-id": "sess_1",
        },
      }),
    );

    const clientAbort = new AbortController();
    const res = await eveGet(
      new Request("http://localhost:3000/api/eve/v1/session/sess_1/stream?startIndex=0", {
        headers: { Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok` },
        signal: clientAbort.signal,
      }),
      { params: Promise.resolve({ path: ["v1", "session", "sess_1", "stream"] }) },
    );

    expect(res.status).toBe(200);
    expect(res.headers.get("Content-Type")).toBe("application/x-ndjson");
    expect(res.headers.get("Cache-Control")).toBe("no-cache, no-transform");
    expect(res.headers.get("x-eve-stream-version")).toBe("27");
    expect(res.headers.get("x-eve-stream-tail-index")).toBe("1");
    expect(res.headers.get("x-eve-stream-format")).toBe("ndjson");
    expect(res.headers.get("x-eve-session-id")).toBe("sess_1");
    const forwardedHeaders = new Headers(fetchSpy.mock.calls[0]?.[1]?.headers);
    expect(forwardedHeaders.get("Authorization")).toBe(`Bearer ${jwt}`);

    const reader = res.body!.getReader();
    const firstChunk = await reader.read();
    expect(new TextDecoder().decode(firstChunk.value)).toContain("turn.started");

    // Enqueue second chunk while stream remains open (proving unbuffered progressive streaming)
    controllerRef!.enqueue(encoder.encode('{"cursor":2,"event":{"type":"text.delta"}}\n'));
    const secondChunk = await reader.read();
    expect(new TextDecoder().decode(secondChunk.value)).toContain("text.delta");

    await reader.cancel();
    expect(upstreamCancelled).toBe(true);
  });

  it("isolates concurrent sessions across two distinct operators without cross-talk", async () => {
    const jwtAlice = createFakeJwt({ sub: "alice", exp: Math.floor(Date.now() / 1000) + 600 });
    const jwtBob = createFakeJwt({ sub: "bob", exp: Math.floor(Date.now() / 1000) + 600 });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      const authHeader = new Headers(init?.headers).get("Authorization");
      if (authHeader === `Bearer ${jwtAlice}`) {
        await new Promise((r) => setTimeout(r, 15));
        return new Response(JSON.stringify({ operator: "alice" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (authHeader === `Bearer ${jwtBob}`) {
        return new Response(JSON.stringify({ operator: "bob" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 });
    });

    const [aliceRes, bobRes] = await Promise.all([
      evePost(
        new Request("http://localhost:3000/api/eve/v1/session", {
          method: "POST",
          headers: {
            Origin: "http://localhost:3000",
            Cookie: `qm_session=${jwtAlice}; qm_csrf=csrf-alice`,
            "X-CSRF-Token": "csrf-alice",
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ message: "hello" }),
        }),
        { params: Promise.resolve({ path: ["v1", "session"] }) },
      ),
      evePost(
        new Request("http://localhost:3000/api/eve/v1/session", {
          method: "POST",
          headers: {
            Origin: "http://localhost:3000",
            Cookie: `qm_session=${jwtBob}; qm_csrf=csrf-bob`,
            "X-CSRF-Token": "csrf-bob",
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ message: "hello" }),
        }),
        { params: Promise.resolve({ path: ["v1", "session"] }) },
      ),
    ]);

    expect(await aliceRes.json()).toEqual({ operator: "alice" });
    expect(await bobRes.json()).toEqual({ operator: "bob" });
  });

  it("allows human-readable case references like CASE-0003 through allowlisted case routes", async () => {
    const jwt = createFakeJwt({ sub: "op-a", exp: Math.floor(Date.now() / 1000) + 600 });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ case: { case_reference: "CASE-0003" } }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const res = await backendGet(
      new Request("http://localhost:3000/api/backend/cases/CASE-0003", {
        headers: { Cookie: `qm_session=${jwt}; qm_csrf=csrf-tok` },
      }),
      { params: Promise.resolve({ path: ["cases", "CASE-0003"] }) },
    );
    expect(res.status).toBe(200);
    expect(fetchSpy.mock.calls[0]?.[0]).toBe("http://backend.internal:8000/cases/CASE-0003");
  });

  it("handles POST /api/eve/v1/session: 202 valid auth, 401 expired/missing, and 503 preserves qm_session cookie", async () => {
    const expiredJwt = createFakeJwt({ sub: "op-exp", exp: Math.floor(Date.now() / 1000) - 60 });
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    const expiredRes = await evePost(
      new Request("http://localhost:3000/api/eve/v1/session", {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${expiredJwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({}),
      }),
      { params: Promise.resolve({ path: ["v1", "session"] }) },
    );
    expect(expiredRes.status).toBe(401);
    expect(fetchSpy).not.toHaveBeenCalled();

    const validJwt = createFakeJwt({ sub: "op-live", exp: Math.floor(Date.now() / 1000) + 600 });

    // Upstream Eve 503 auth_not_configured must NOT wipe valid operator login cookies
    fetchSpy.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          code: "auth_not_configured",
          error: "QUEUEMIND_AUTH_SECRET is not configured for Eve authentication.",
          ok: false,
        }),
        { status: 503, headers: { "Content-Type": "application/json" } },
      ),
    );
    const misconfigRes = await evePost(
      new Request("http://localhost:3000/api/eve/v1/session", {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${validJwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({}),
      }),
      { params: Promise.resolve({ path: ["v1", "session"] }) },
    );
    expect(misconfigRes.status).toBe(503);
    expect(extractSetCookieHeaders(misconfigRes.headers)).toHaveLength(0);

    // Valid authenticated Eve session creation forwards Bearer JWT and hides raw JWT from response
    fetchSpy.mockResolvedValueOnce(
      new Response(
        JSON.stringify({ ok: true, sessionId: "wrun_test_123", deliveryId: "del_123" }),
        { status: 202, headers: { "Content-Type": "application/json" } },
      ),
    );
    const okRes = await evePost(
      new Request("http://localhost:3000/api/eve/v1/session", {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${validJwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({}),
      }),
      { params: Promise.resolve({ path: ["v1", "session"] }) },
    );
    expect(okRes.status).toBe(202);
    const okText = await okRes.text();
    expect(JSON.parse(okText)).toEqual({ ok: true, sessionId: "wrun_test_123", deliveryId: "del_123" });
    expect(okText).not.toContain(validJwt);
    const calledHeaders = new Headers(fetchSpy.mock.calls[1]?.[1]?.headers);
    expect(calledHeaders.get("Authorization")).toBe(`Bearer ${validJwt}`);
  });

  it("enforces allowlist and CSRF for Stage 3 verification, drafts, decision, and deliver BFF routes", async () => {
    const validJwt = createFakeJwt({
      sub: "mgr-1",
      tenant_id: "tttttttt-0000-4000-8000-000000000001",
      role: "support_manager",
      exp: Math.floor(Date.now() / 1000) + 600,
    });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(
      async () =>
        new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );

    const verifRes = await backendGet(
      new Request("http://localhost:3000/api/backend/cases/CASE-0001/verification/refund", {
        headers: { Cookie: `qm_session=${validJwt}; qm_csrf=csrf-tok` },
      }),
      { params: Promise.resolve({ path: ["cases", "CASE-0001", "verification", "refund"] }) },
    );
    expect(verifRes.status).toBe(200);

    const deliverRes = await backendPost(
      new Request(`http://localhost:3000/api/backend/cases/CASE-0001/drafts/${CASE_UUID}/deliver`, {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${validJwt}; qm_csrf=csrf-tok`,
          "X-CSRF-Token": "csrf-tok",
          "Idempotency-Key": "del-key-1",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ timeout_seconds: 5 }),
      }),
      { params: Promise.resolve({ path: ["cases", "CASE-0001", "drafts", CASE_UUID, "deliver"] }) },
    );
    expect(deliverRes.status).toBe(200);
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });
});
