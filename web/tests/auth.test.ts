// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST as loginPost } from "@/app/api/auth/login/route";
import { POST as logoutPost } from "@/app/api/auth/logout/route";
import { GET as meGet } from "@/app/api/auth/me/route";
import { createFakeJwt, extractSetCookieHeaders, parseCookieAttributes } from "./helpers";

const ORIG_ENV = { ...process.env };

function resetEnv() {
  for (const key of Object.keys(process.env)) {
    if (!(key in ORIG_ENV)) {
      delete process.env[key];
    }
  }
  Object.assign(process.env, ORIG_ENV);
}

describe("Stage 3 BFF Authentication & Cookie Security", () => {
  beforeEach(() => {
    resetEnv();
    process.env.QUEUEMIND_API_URL = "http://backend.internal:8000";
    process.env.QUEUEMIND_WEB_ORIGIN = "http://localhost:3000";
  });

  afterEach(() => {
    vi.restoreAllMocks();
    resetEnv();
  });

  it("logs in via FastAPI, sets HttpOnly/SameSite/Path cookies, and omits JWT from response JSON", async () => {
    const exp = Math.floor(Date.now() / 1000) + 1800;
    const rawJwt = createFakeJwt({ sub: "user-1", exp, iss: "queuemind-api", aud: "queuemind" });

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          access_token: rawJwt,
          token_type: "bearer",
          expires_in: 1800,
          user: {
            id: "11111111-1111-4111-8111-111111111111",
            tenant_id: "22222222-2222-4222-8222-222222222222",
            username: "ops_lead",
            display_name: "Ops Lead",
            role: "ops_lead",
            is_active: true,
            created_at: "2026-12-12T00:00:00Z",
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const request = new Request("http://localhost:3000/api/auth/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: "http://localhost:3000",
      },
      body: JSON.stringify({ username: "ops_lead", password: "secret-password", tenant_slug: "acme" }),
    });

    const response = await loginPost(request);
    expect(response.status).toBe(200);

    const rawText = await response.text();
    expect(rawText).not.toContain(rawJwt);
    expect(rawText).not.toContain("access_token");
    const parsed = JSON.parse(rawText);
    expect(parsed).toEqual({
      authenticated: true,
      user: expect.objectContaining({
        username: "ops_lead",
        role: "ops_lead",
      }),
    });

    const cookies = extractSetCookieHeaders(response.headers).map(parseCookieAttributes);
    const sessionCookie = cookies.find((c) => c.name === "qm_session");
    const csrfCookie = cookies.find((c) => c.name === "qm_csrf");

    expect(sessionCookie).toBeDefined();
    expect(sessionCookie?.value).toBe(rawJwt);
    expect(sessionCookie?.attributes.get("httponly")).toBe(true);
    expect(sessionCookie?.attributes.get("samesite")?.toString().toLowerCase()).toBe("lax");
    expect(sessionCookie?.attributes.get("path")).toBe("/");
    expect(Number(sessionCookie?.attributes.get("max-age"))).toBeGreaterThan(1700);
    expect(Number(sessionCookie?.attributes.get("max-age"))).toBeLessThanOrEqual(1800);

    expect(csrfCookie).toBeDefined();
    expect(csrfCookie?.value).toHaveLength(64);
    expect(csrfCookie?.attributes.has("httponly")).toBe(false);

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(fetchSpy.mock.calls[0]?.[0]).toBe("http://backend.internal:8000/auth/token");
  });

  it("marks session and csrf cookies Secure when production/HTTPS mode is enabled", async () => {
    process.env.QUEUEMIND_COOKIE_SECURE = "true";
    const exp = Math.floor(Date.now() / 1000) + 900;
    const rawJwt = createFakeJwt({ sub: "user-1", exp });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          access_token: rawJwt,
          token_type: "bearer",
          expires_in: 900,
          user: {
            id: "11111111-1111-4111-8111-111111111111",
            tenant_id: "22222222-2222-4222-8222-222222222222",
            username: "admin_op",
            display_name: "Admin Operator",
            role: "admin",
            is_active: true,
            created_at: "2026-12-12T00:00:00Z",
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const request = new Request("http://localhost:3000/api/auth/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: "http://localhost:3000",
      },
      body: JSON.stringify({ username: "admin_op", password: "secret-password" }),
    });

    const response = await loginPost(request);
    expect(response.status).toBe(200);
    const cookies = extractSetCookieHeaders(response.headers).map(parseCookieAttributes);
    expect(cookies.find((c) => c.name === "qm_session")?.attributes.get("secure")).toBe(true);
    expect(cookies.find((c) => c.name === "qm_csrf")?.attributes.get("secure")).toBe(true);
  });

  it("returns 401 and sets no cookies on invalid credentials", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Invalid username or password" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const request = new Request("http://localhost:3000/api/auth/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: "http://localhost:3000",
      },
      body: JSON.stringify({ username: "ops_lead", password: "wrong" }),
    });

    const response = await loginPost(request);
    expect(response.status).toBe(401);
    expect(extractSetCookieHeaders(response.headers)).toHaveLength(0);
  });

  it("rejects login from untrusted foreign Origin", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const request = new Request("http://localhost:3000/api/auth/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: "https://evil.example",
      },
      body: JSON.stringify({ username: "ops_lead", password: "pw" }),
    });

    const response = await loginPost(request);
    expect(response.status).toBe(403);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("returns 401 from /api/auth/me when session cookie is missing", async () => {
    const response = await meGet(new Request("http://localhost:3000/api/auth/me"));
    expect(response.status).toBe(401);
  });

  it("returns 401 and clears cookies from /api/auth/me when JWT is expired locally", async () => {
    const expiredJwt = createFakeJwt({
      sub: "user-1",
      exp: Math.floor(Date.now() / 1000) - 60,
    });
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    const request = new Request("http://localhost:3000/api/auth/me", {
      headers: { Cookie: `qm_session=${expiredJwt}; qm_csrf=abc` },
    });
    const response = await meGet(request);
    expect(response.status).toBe(401);
    expect(fetchSpy).not.toHaveBeenCalled();

    const cleared = extractSetCookieHeaders(response.headers).map(parseCookieAttributes);
    expect(cleared.find((c) => c.name === "qm_session")?.attributes.get("max-age")).toBe("0");
    expect(cleared.find((c) => c.name === "qm_csrf")?.attributes.get("max-age")).toBe("0");
  });

  it("verifies active session via /api/auth/me without leaking JWT", async () => {
    const validJwt = createFakeJwt({
      sub: "user-1",
      exp: Math.floor(Date.now() / 1000) + 600,
    });
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          user_id: "11111111-1111-4111-8111-111111111111",
          tenant_id: "22222222-2222-4222-8222-222222222222",
          tenant_slug: "default",
          username: "manager_1",
          display_name: "Manager One",
          role: "support_manager",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const response = await meGet(
      new Request("http://localhost:3000/api/auth/me", {
        headers: { Cookie: `qm_session=${validJwt}; qm_csrf=csrf123` },
      }),
    );
    expect(response.status).toBe(200);
    const bodyText = await response.text();
    expect(bodyText).not.toContain(validJwt);
    expect(JSON.parse(bodyText)).toEqual({
      authenticated: true,
      principal: {
        user_id: "11111111-1111-4111-8111-111111111111",
        tenant_id: "22222222-2222-4222-8222-222222222222",
        tenant_slug: "default",
        username: "manager_1",
        display_name: "Manager One",
        role: "support_manager",
      },
    });
  });

  it("rejects login credentials in URL query params and omits blank tenant_slug forwarding", async () => {
    const exp = Math.floor(Date.now() / 1000) + 1800;
    const rawJwt = createFakeJwt({ sub: "user-1", exp, iss: "queuemind-api", aud: "queuemind" });

    const consoleSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const queryReject = await loginPost(
      new Request("http://localhost:3000/api/auth/login?username=demo-admin&password=secret", {
        method: "POST",
        headers: { "Content-Type": "application/json", Origin: "http://localhost:3000" },
        body: JSON.stringify({ username: "demo-admin", password: "secret" }),
      }),
    );
    expect(queryReject.status).toBe(400);

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          access_token: rawJwt,
          token_type: "bearer",
          expires_in: 1800,
          user: {
            id: "11111111-1111-4111-8111-111111111111",
            tenant_id: "00000000-0000-4000-8000-000000000001",
            username: "demo-admin",
            display_name: "Demo Admin",
            role: "admin",
            is_active: true,
            created_at: "2026-12-12T00:00:00Z",
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const blankTenantResp = await loginPost(
      new Request("http://localhost:3000/api/auth/login", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Origin: "http://localhost:3000",
        },
        body: JSON.stringify({
          username: "demo-admin",
          password: "secret-password",
          tenant_slug: "",
        }),
      }),
    );
    expect(blankTenantResp.status).toBe(200);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const forwardedBody = JSON.parse(String(fetchSpy.mock.calls[0]?.[1]?.body));
    expect(forwardedBody).toEqual({
      username: "demo-admin",
      password: "secret-password",
    });
    expect("tenant_slug" in forwardedBody).toBe(false);
    expect(consoleSpy).not.toHaveBeenCalled();
    consoleSpy.mockRestore();
  });

  it("clears both cookies on authenticated CSRF-valid logout and blocks CSRF-invalid logout", async () => {
    const validJwt = createFakeJwt({
      sub: "user-1",
      exp: Math.floor(Date.now() / 1000) + 600,
    });

    const badLogout = await logoutPost(
      new Request("http://localhost:3000/api/auth/logout", {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${validJwt}; qm_csrf=expected-token`,
          "X-CSRF-Token": "wrong-token",
        },
      }),
    );
    expect(badLogout.status).toBe(403);

    const goodLogout = await logoutPost(
      new Request("http://localhost:3000/api/auth/logout", {
        method: "POST",
        headers: {
          Origin: "http://localhost:3000",
          Cookie: `qm_session=${validJwt}; qm_csrf=expected-token`,
          "X-CSRF-Token": "expected-token",
        },
      }),
    );
    expect(goodLogout.status).toBe(200);
    const cookies = extractSetCookieHeaders(goodLogout.headers).map(parseCookieAttributes);
    expect(cookies.find((c) => c.name === "qm_session")?.attributes.get("max-age")).toBe("0");
    expect(cookies.find((c) => c.name === "qm_csrf")?.attributes.get("max-age")).toBe("0");
  });
});
