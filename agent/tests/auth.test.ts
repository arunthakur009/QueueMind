import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, test } from "node:test";
import { routeAuth } from "eve/channels/auth";
import type { SessionAuthContext, SessionContext } from "eve/context";

import {
  assertProductionAuthConfigured,
  buildEveChannelAuth,
  clearVerifiedTokenVault,
  isExplicitLocalDevMode,
  OperatorAuthError,
  QUEUEMIND_JWT_AUDIENCE,
  QUEUEMIND_JWT_ISSUER,
  readMonorepoDevAuthSecret,
  resolveConfiguredAuthSecret,
  resolveOperatorTokenFromSession,
  verifyQueueMindJwt,
} from "../agent/lib/auth.ts";
import { callBackend, CaseSchema, resetBackendAuthCache } from "../agent/lib/backend.ts";
import listCasesTool from "../agent/tools/list_cases.ts";
import { resolvePythonRuntime } from "./python_env.ts";

const TEST_SECRET = "unit-test-shared-hmac-secret-at-least-32-chars!";
const ORIGINAL_ENV = { ...process.env };

function signTestJwt(
  payloadOverrides: Record<string, unknown> = {},
  options: {
    secret?: string;
    headerOverrides?: Record<string, unknown>;
  } = {},
): string {
  const nowSec = Math.floor(Date.now() / 1000);
  const header = { alg: "HS256", typ: "JWT", ...options.headerOverrides };
  const payload = {
    sub: "11111111-1111-4111-8111-111111111111",
    tenant_id: "00000000-0000-0000-0000-000000000001",
    username: "ops-operator",
    role: "support_manager",
    iat: nowSec - 5,
    exp: nowSec + 3600,
    jti: "jti-test-001",
    iss: QUEUEMIND_JWT_ISSUER,
    aud: QUEUEMIND_JWT_AUDIENCE,
    ...payloadOverrides,
  };
  const headerB64 = Buffer.from(JSON.stringify(header), "utf8").toString("base64url");
  const payloadB64 = Buffer.from(JSON.stringify(payload), "utf8").toString("base64url");
  const sig = crypto
    .createHmac("sha256", Buffer.from(options.secret ?? TEST_SECRET, "utf8"))
    .update(`${headerB64}.${payloadB64}`, "ascii")
    .digest("base64url");
  return `${headerB64}.${payloadB64}.${sig}`;
}

function makeSessionFromAuth(
  authContext: SessionAuthContext | null,
  opts: {
    sessionId?: string;
    parent?: SessionContext["session"]["parent"];
  } = {},
): SessionContext["session"] {
  return {
    id: opts.sessionId ?? "session_test_root",
    auth: {
      current: authContext,
      initiator: authContext,
    },
    turn: { id: "turn_0", sequence: 0 },
    ...(opts.parent ? { parent: opts.parent } : {}),
  };
}

async function expectAuthSuccess(
  req: Request,
  policies: ReturnType<typeof buildEveChannelAuth>,
): Promise<SessionAuthContext> {
  const res = await routeAuth(req, policies);
  assert.equal(res instanceof Response, false, "expected SessionAuthContext, got Response");
  return res as SessionAuthContext;
}

async function expectAuthRejected(
  req: Request,
  policies: ReturnType<typeof buildEveChannelAuth>,
  expectedStatus: number,
  label: string,
): Promise<void> {
  const res = await routeAuth(req, policies);
  assert.ok(res instanceof Response, `${label} should return Response`);
  assert.equal(res.status, expectedStatus, `${label} returned status ${res.status}`);
  const text = await res.text();
  assert.equal(text.includes(TEST_SECRET), false, `${label} leaked secret`);
}

afterEach(() => {
  process.env = { ...ORIGINAL_ENV };
  clearVerifiedTokenVault();
  resetBackendAuthCache();
});

test("verifies valid QueueMind Stage 1 JWT and hides raw JWT from attributes", async () => {
  const jwt = signTestJwt({
    sub: "22222222-2222-4222-8222-222222222222",
    tenant_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    username: "manager-anita",
    role: "support_manager",
  });

  const env = { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: TEST_SECRET };
  const req = new Request("http://127.0.0.1:3000/eve/v1/session", {
    method: "POST",
    headers: { Authorization: `Bearer ${jwt}` },
  });

  const auth = await expectAuthSuccess(req, buildEveChannelAuth({ env }));
  assert.equal(auth.authenticator, "queuemind-jwt");
  assert.equal(auth.principalType, "user");
  assert.equal(auth.principalId, "22222222-2222-4222-8222-222222222222");
  assert.equal(auth.attributes.tenantId, "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa");
  assert.equal(auth.attributes.username, "manager-anita");
  assert.equal(auth.attributes.role, "support_manager");
  assert.ok(typeof auth.attributes.tokenRef === "string");
  assert.notEqual(auth.attributes.tokenRef, jwt);
  assert.equal(JSON.stringify(auth).includes(jwt), false);
});

test("cross-runtime parity: Node verifier validates token minted by Python tokens.py", () => {
  const { repoRoot, pythonBin } = resolvePythonRuntime();

  const pyToken = execFileSync(
    pythonBin,
    [
      "-c",
      [
        "from uuid import UUID",
        "from queuemind.enums import UserRole",
        "from queuemind.security.tokens import create_access_token",
        `print(create_access_token(user_id=UUID("33333333-3333-4333-8333-333333333333"), tenant_id=UUID("00000000-0000-0000-0000-000000000001"), username="py-ops", role=UserRole.OPS_LEAD, secret="${TEST_SECRET}"))`,
      ].join("; "),
    ],
    { cwd: repoRoot, encoding: "utf8" },
  ).trim();

  const claims = verifyQueueMindJwt(pyToken, { secret: TEST_SECRET });
  assert.equal(claims.userId, "33333333-3333-4333-8333-333333333333");
  assert.equal(claims.tenantId, "00000000-0000-0000-0000-000000000001");
  assert.equal(claims.username, "py-ops");
  assert.equal(claims.role, "ops_lead");
});

test("rejects missing, malformed, bad-sig, expired, wrong iss/aud, invalid claims, and legacy JWTs", async () => {
  const env = { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: TEST_SECRET };
  const policies = buildEveChannelAuth({ env });

  await expectAuthRejected(
    new Request("http://127.0.0.1:3000/eve/v1/session", { method: "POST" }),
    policies,
    401,
    "missing auth",
  );

  // Legacy token lacking iss and aud MUST be rejected by Eve channel auth
  const legacyNoIssAud = (() => {
    const nowSec = Math.floor(Date.now() / 1000);
    const h = Buffer.from(JSON.stringify({ alg: "HS256", typ: "JWT" })).toString("base64url");
    const p = Buffer.from(
      JSON.stringify({
        sub: "11111111-1111-4111-8111-111111111111",
        tenant_id: "00000000-0000-0000-0000-000000000001",
        username: "legacy-op",
        role: "ops_lead",
        iat: nowSec - 10,
        exp: nowSec + 3600,
      }),
    ).toString("base64url");
    const s = crypto
      .createHmac("sha256", Buffer.from(TEST_SECRET, "utf8"))
      .update(`${h}.${p}`, "ascii")
      .digest("base64url");
    return `${h}.${p}.${s}`;
  })();

  const invalidCases: Array<{ name: string; header: string }> = [
    { name: "malformed", header: "Bearer not-a-jwt" },
    { name: "non-bearer", header: "Basic dXNlcjpwYXNz" },
    {
      name: "invalid signature",
      header: `Bearer ${signTestJwt({}, { secret: "wrong-secret-012345678901234567890123" })}`,
    },
    {
      name: "expired",
      header: `Bearer ${signTestJwt({ exp: Math.floor(Date.now() / 1000) - 60 })}`,
    },
    { name: "wrong issuer", header: `Bearer ${signTestJwt({ iss: "attacker-iss" })}` },
    { name: "wrong audience", header: `Bearer ${signTestJwt({ aud: "other-app" })}` },
    { name: "non-uuid sub", header: `Bearer ${signTestJwt({ sub: "not-a-uuid" })}` },
    { name: "missing tenant_id", header: `Bearer ${signTestJwt({ tenant_id: "bad" })}` },
    { name: "invalid role", header: `Bearer ${signTestJwt({ role: "superadmin" })}` },
    { name: "blank username", header: `Bearer ${signTestJwt({ username: "   " })}` },
    { name: "legacy token without iss/aud", header: `Bearer ${legacyNoIssAud}` },
  ];

  for (const tc of invalidCases) {
    await expectAuthRejected(
      new Request("http://127.0.0.1:3000/eve/v1/session", {
        method: "POST",
        headers: { Authorization: tc.header },
      }),
      policies,
      401,
      tc.name,
    );
  }
});

test("production mode rejects localDev bypass and fails safely when QUEUEMIND_AUTH_SECRET missing", async () => {
  const prodWithDevFlag = {
    NODE_ENV: "production",
    QUEUEMIND_ENV: "production",
    EVE_DEV: "1",
    QUEUEMIND_ALLOW_LOCAL_DEV_AUTH: "1",
    QUEUEMIND_AUTH_SECRET: TEST_SECRET,
  };
  assert.equal(isExplicitLocalDevMode(prodWithDevFlag), false);

  await expectAuthRejected(
    new Request("http://127.0.0.1:3000/eve/v1/session", { method: "POST" }),
    buildEveChannelAuth({ env: prodWithDevFlag }),
    401,
    "prod rejects missing auth even with EVE_DEV=1",
  );

  const missingSecretEnv = { NODE_ENV: "production", QUEUEMIND_ENV: "production" };
  assert.throws(() => assertProductionAuthConfigured(undefined, missingSecretEnv), OperatorAuthError);
  await expectAuthRejected(
    new Request("http://127.0.0.1:3000/eve/v1/session", { method: "POST" }),
    buildEveChannelAuth({ env: missingSecretEnv }),
    503,
    "prod missing secret returns 503",
  );

  // Even in local dev, forged Bearer token never falls through to localDev()
  const devPolicies = buildEveChannelAuth({
    env: { EVE_DEV: "1", QUEUEMIND_AUTH_SECRET: TEST_SECRET },
  });
  await expectAuthRejected(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: "Bearer invalid.jwt.token" },
    }),
    devPolicies,
    401,
    "forged bearer in dev does not fall through to localDev",
  );

  // local-dev session context is rejected outside explicit dev mode
  assert.throws(
    () =>
      resolveOperatorTokenFromSession(
        makeSessionFromAuth({
          authenticator: "local-dev",
          principalId: "local-dev",
          principalType: "operator",
          attributes: {},
        }),
        { env: prodWithDevFlag },
      ),
    OperatorAuthError,
  );
});

test("untrusted identity headers cannot override JWT operator, role, or tenant", async () => {
  const jwtAgentA = signTestJwt({
    sub: "44444444-4444-4444-8444-444444444444",
    tenant_id: "00000000-0000-0000-0000-000000000001",
    username: "agent-alpha",
    role: "support_agent",
  });
  const env = { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: TEST_SECRET };
  const req = new Request("http://127.0.0.1:3000/eve/v1/session", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${jwtAgentA}`,
      "X-User-ID": "99999999-9999-4999-8999-999999999999",
      "X-Tenant-ID": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
      "X-Role": "admin",
    },
  });

  const auth = await expectAuthSuccess(req, buildEveChannelAuth({ env }));
  assert.equal(auth.principalId, "44444444-4444-4444-8444-444444444444");
  assert.equal(auth.attributes.tenantId, "00000000-0000-0000-0000-000000000001");
  assert.equal(auth.attributes.role, "support_agent");
});

test("concurrent sessions and specialist delegation preserve isolated per-operator JWTs without service fallback", async () => {
  // Poison env with privileged token to prove operator sessions NEVER use it
  process.env.QUEUEMIND_BACKEND_TOKEN = "privileged-static-token-must-never-be-used";

  const jwtTenantA = signTestJwt({
    sub: "aaaa1111-1111-4111-8111-111111111111",
    tenant_id: "aaaaaaaa-0000-4000-8000-00000000000a",
    username: "agent-tenant-a",
    role: "support_agent",
    jti: "jti-tenant-a",
  });
  const jwtTenantB = signTestJwt({
    sub: "bbbb2222-2222-4222-8222-222222222222",
    tenant_id: "bbbbbbbb-0000-4000-8000-00000000000b",
    username: "mgr-tenant-b",
    role: "support_manager",
    jti: "jti-tenant-b",
  });

  const env = { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: TEST_SECRET };
  const policies = buildEveChannelAuth({ env });

  const authA = await expectAuthSuccess(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${jwtTenantA}` },
    }),
    policies,
  );
  const authB = await expectAuthSuccess(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${jwtTenantB}` },
    }),
    policies,
  );

  const sessionA = makeSessionFromAuth(authA, { sessionId: "sess_A" });
  const sessionB = makeSessionFromAuth(authB, { sessionId: "sess_B" });

  // Delegated specialist session inherits auth.current from parent session A
  const specialistSessionA = makeSessionFromAuth(authA, {
    sessionId: "sess_specialist_A",
    parent: {
      callId: "call_delegate_1",
      rootSessionId: "sess_A",
      sessionId: "sess_A",
      turn: { id: "turn_0", sequence: 0 },
    },
  });

  const observed: Array<{ session: string; auth: string | null }> = [];
  await Promise.all([
    callBackend("/cases", CaseSchema.array(), {
      session: sessionA,
      fetchImpl: async (_u, init) => {
        await new Promise((r) => setTimeout(r, 15));
        observed.push({ session: "rootA", auth: new Headers(init?.headers).get("Authorization") });
        return new Response("[]", { status: 200 });
      },
      sleepImpl: async () => {},
    }),
    callBackend("/cases", CaseSchema.array(), {
      session: sessionB,
      fetchImpl: async (_u, init) => {
        observed.push({ session: "rootB", auth: new Headers(init?.headers).get("Authorization") });
        return new Response("[]", { status: 200 });
      },
      sleepImpl: async () => {},
    }),
    callBackend("/cases", CaseSchema.array(), {
      session: specialistSessionA,
      fetchImpl: async (_u, init) => {
        await new Promise((r) => setTimeout(r, 5));
        observed.push({
          session: "specialistA",
          auth: new Headers(init?.headers).get("Authorization"),
        });
        return new Response("[]", { status: 200 });
      },
      sleepImpl: async () => {},
    }),
  ]);

  const map = Object.fromEntries(observed.map((x) => [x.session, x.auth]));
  assert.equal(map.rootA, `Bearer ${jwtTenantA}`);
  assert.equal(map.specialistA, `Bearer ${jwtTenantA}`);
  assert.equal(map.rootB, `Bearer ${jwtTenantB}`);
  assert.notEqual(map.rootA, `Bearer ${process.env.QUEUEMIND_BACKEND_TOKEN}`);
});

test("root tool execute passes ctx.session and blocks unauthenticated/tampered session contexts", async () => {
  await assert.rejects(
    async () =>
      await listCasesTool.execute(
        {},
        {
          session: makeSessionFromAuth(null),
        } as unknown as Parameters<typeof listCasesTool.execute>[1],
      ),
    OperatorAuthError,
  );

  // Tampering attributes.role after auth verification fails closed
  const jwt = signTestJwt({ role: "support_agent" });
  const env = { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: TEST_SECRET };
  const auth = await expectAuthSuccess(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${jwt}` },
    }),
    buildEveChannelAuth({ env }),
  );

  const tamperedAuth: SessionAuthContext = {
    ...auth,
    attributes: { ...auth.attributes, role: "admin" },
  };
  assert.throws(
    () => resolveOperatorTokenFromSession(makeSessionFromAuth(tamperedAuth)),
    /mismatch/i,
  );

  // Tampering attributes.username or issuer also fails closed
  const tamperedUsername: SessionAuthContext = {
    ...auth,
    attributes: { ...auth.attributes, username: "other-user" },
  };
  assert.throws(
    () => resolveOperatorTokenFromSession(makeSessionFromAuth(tamperedUsername)),
    /mismatch/i,
  );

  const tamperedIssuer: SessionAuthContext = {
    ...auth,
    issuer: "forged-issuer",
  };
  assert.throws(
    () => resolveOperatorTokenFromSession(makeSessionFromAuth(tamperedIssuer)),
    /missing verified identity/i,
  );

  // Reusing another operator's tokenRef with mismatched principalId fails closed
  const jwtOther = signTestJwt({
    sub: "55555555-5555-4555-8555-555555555555",
    tenant_id: "00000000-0000-4000-8000-000000000001",
    username: "ops-operator",
    role: "support_agent",
  });
  await expectAuthSuccess(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${jwtOther}` },
    }),
    buildEveChannelAuth({ env }),
  );
  const stolenTokenRefAuth: SessionAuthContext = {
    ...auth,
    principalId: "66666666-6666-4666-8666-666666666666",
  };
  assert.throws(
    () => resolveOperatorTokenFromSession(makeSessionFromAuth(stolenTokenRefAuth)),
    /mismatch/i,
  );
});

test("missing QUEUEMIND_AUTH_SECRET in non-prod dev returns 503 (never 401) while preserving explicit localDev", async () => {
  const jwt = signTestJwt();
  const missingDevEnv: NodeJS.ProcessEnv = { NODE_ENV: "development" };
  await expectAuthRejected(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${jwt}` },
    }),
    buildEveChannelAuth({ env: missingDevEnv }),
    503,
    "non-prod missing secret with bearer header returns 503 auth_not_configured",
  );

  // Explicit EVE_DEV=1 without Authorization header still delegates to localDev()
  process.env.NODE_ENV = "development";
  process.env.EVE_DEV = "1";
  const eveDevEnv: NodeJS.ProcessEnv = { NODE_ENV: "development", EVE_DEV: "1" };
  const devResult = await expectAuthSuccess(
    new Request("http://127.0.0.1:3000/eve/v1/session", { method: "POST" }),
    buildEveChannelAuth({ env: eveDevEnv }),
  );
  assert.equal(devResult.authenticator, "local-dev");

  // Explicit EVE_DEV=1 WITH Authorization header when secret is missing fails 503 (never falls through)
  await expectAuthRejected(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${jwt}` },
    }),
    buildEveChannelAuth({ env: eveDevEnv }),
    503,
    "EVE_DEV with bearer header and missing secret returns 503",
  );
});

test("monorepo root .env fallback loads shared secret in non-prod dev only and respects precedence", () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qm_monorepo_env_"));
  const envPath = path.join(tmpDir, ".env");
  try {
    fs.writeFileSync(
      envPath,
      [
        "# comment line",
        'QUEUEMIND_AUTH_SECRET="monorepo-shared-secret-at-least-32-chars!"',
      ].join("\n"),
      "utf8",
    );

    const devEnv: NodeJS.ProcessEnv = { NODE_ENV: "development" };
    assert.equal(
      readMonorepoDevAuthSecret(devEnv, envPath),
      "monorepo-shared-secret-at-least-32-chars!",
    );
    assert.equal(
      resolveConfiguredAuthSecret(undefined, devEnv, {
        allowMonorepoEnvFallback: true,
        monorepoEnvPath: envPath,
      }),
      "monorepo-shared-secret-at-least-32-chars!",
    );

    // Explicit env.QUEUEMIND_AUTH_SECRET takes precedence over fallback
    assert.equal(
      resolveConfiguredAuthSecret(
        undefined,
        { NODE_ENV: "development", QUEUEMIND_AUTH_SECRET: "explicit-agent-secret-overrides-32chars!" },
        { allowMonorepoEnvFallback: true, monorepoEnvPath: envPath },
      ),
      "explicit-agent-secret-overrides-32chars!",
    );

    // Production and test runtimes NEVER read parent .env fallback
    assert.equal(readMonorepoDevAuthSecret({ NODE_ENV: "production" }, envPath), undefined);
    assert.equal(readMonorepoDevAuthSecret({ QUEUEMIND_ENV: "production" }, envPath), undefined);
    assert.equal(readMonorepoDevAuthSecret({ NODE_ENV: "test" }, envPath), undefined);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
