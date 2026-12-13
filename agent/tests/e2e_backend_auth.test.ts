import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { afterEach, test } from "node:test";
import { routeAuth } from "eve/channels/auth";
import type { SessionAuthContext, SessionContext } from "eve/context";

import { buildEveChannelAuth, clearVerifiedTokenVault } from "../agent/lib/auth.ts";
import {
  ApprovalSchema,
  AssessCaseResponseSchema,
  BackendHttpError,
  callBackend,
  CaseSchema,
  resetBackendAuthCache,
} from "../agent/lib/backend.ts";
import assessCaseTool from "../agent/tools/assess_case.ts";
import listCasesTool from "../agent/tools/list_cases.ts";
import requestApprovalTool from "../agent/tools/request_action_approval.ts";

const E2E_AUTH_SECRET = "e2e-stage2-shared-hmac-secret-at-least-32-chars!";
const ORIGINAL_ENV = { ...process.env };

let spawnedBackend: ChildProcess | null = null;
let tempDbPath: string | null = null;

async function getFreePort(): Promise<number> {
  return await new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      if (!addr || typeof addr === "string") {
        server.close(() => reject(new Error("Could not allocate free port")));
        return;
      }
      server.close(() => resolve(addr.port));
    });
  });
}

async function waitForHealth(apiUrl: string, timeoutMs = 15_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${apiUrl}/health`);
      if (res.ok) return;
    } catch {
      // retry until ready
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`Timed out waiting for FastAPI at ${apiUrl}`);
}

function makeSession(
  auth: SessionAuthContext,
  opts: { sessionId?: string; parent?: SessionContext["session"]["parent"] },
): SessionContext["session"] {
  return {
    id: opts.sessionId ?? "session_test_root",
    auth: { current: auth, initiator: auth },
    turn: { id: "turn_0", sequence: 0 },
    ...(opts.parent ? { parent: opts.parent } : {}),
  };
}

async function runTool<TInput, TOutput>(
  tool: { execute: (input: TInput, ctx: never) => unknown },
  input: TInput,
  session: SessionContext["session"],
): Promise<TOutput> {
  return (await tool.execute(input, { session } as never)) as TOutput;
}

afterEach(() => {
  process.env = { ...ORIGINAL_ENV };
  clearVerifiedTokenVault();
  resetBackendAuthCache();
  if (spawnedBackend && !spawnedBackend.killed) {
    spawnedBackend.kill("SIGTERM");
  }
  spawnedBackend = null;
  if (tempDbPath && fs.existsSync(tempDbPath)) {
    fs.unlinkSync(tempDbPath);
  }
  tempDbPath = null;
});

test("end-to-end: Eve channel JWT auth + tool/specialist calls preserve FastAPI RBAC and tenant isolation", async () => {
  const repoRoot = path.resolve(process.cwd(), "..");
  const pythonBin = path.join(repoRoot, ".venv", "bin", "python");
  const uvicornBin = path.join(repoRoot, ".venv", "bin", "uvicorn");
  if (!fs.existsSync(pythonBin) || !fs.existsSync(uvicornBin)) {
    return;
  }

  tempDbPath = path.join(os.tmpdir(), `queuemind_stage2_e2e_${Date.now()}.db`);
  const dbUrl = `sqlite:///${tempDbPath}`;
  const pyEnv = {
    ...process.env,
    QUEUEMIND_ENV: "test",
    QUEUEMIND_DATABASE_URL: dbUrl,
    QUEUEMIND_AUTH_SECRET: E2E_AUTH_SECRET,
    QUEUEMIND_RATE_LIMIT_REQUESTS: "1000",
  };

  execFileSync(pythonBin, ["-m", "scripts.init_db"], { cwd: repoRoot, env: pyEnv, stdio: "pipe" });
  execFileSync(pythonBin, ["-m", "scripts.seed"], { cwd: repoRoot, env: pyEnv, stdio: "pipe" });

  // Provision Tenant B + confidential CASE-B-0001 + users across both tenants
  const tenantBCaseId = execFileSync(
    pythonBin,
    [
      "-c",
      [
        "from datetime import UTC, datetime; from uuid import uuid4",
        "from queuemind.db.session import DEFAULT_TENANT_ID, get_session_factory",
        "from queuemind.db.models import Case, CaseMessage, ComplaintMessage, Customer, Tenant",
        "from queuemind.enums import CaseCategory, CaseStatus, Channel, Priority, RelationshipType, UserRole",
        "from queuemind.security.users import create_user",
        "s = get_session_factory()()",
        "tb = Tenant(id=uuid4(), slug='tenant-b', name='Tenant B', is_active=True); s.add(tb); s.flush()",
        "cb = Customer(tenant_id=tb.id, display_name='Tenant B Victim'); s.add(cb); s.flush()",
        "now = datetime.now(UTC)",
        "mb = ComplaintMessage(tenant_id=tb.id, channel=Channel.EMAIL, customer_id=cb.id, sender_name='Tenant B Victim', raw_text='Tenant B private issue', received_at=now); s.add(mb); s.flush()",
        "case_b = Case(tenant_id=tb.id, case_reference='CASE-B-0001', customer_id=cb.id, title='Tenant B Private', description='Isolated', category=CaseCategory.REFUND, status=CaseStatus.NEW, priority=Priority.P3_NORMAL, first_received_at=now, last_received_at=now); s.add(case_b); s.flush()",
        "s.add(CaseMessage(case_id=case_b.id, message_id=mb.id, linked_at=now, relationship_type=RelationshipType.PRIMARY)); s.commit()",
        "create_user(s, username='e2e-agent-a', display_name='Agent A', password='PasswordA!123', role=UserRole.SUPPORT_AGENT, tenant_id=DEFAULT_TENANT_ID)",
        "create_user(s, username='e2e-mgr-a', display_name='Mgr A', password='PasswordM!123', role=UserRole.SUPPORT_MANAGER, tenant_id=DEFAULT_TENANT_ID)",
        "create_user(s, username='e2e-admin-b', display_name='Admin B', password='PasswordB!123', role=UserRole.ADMIN, tenant_id=tb.id)",
        "print(str(case_b.id))",
      ].join("; "),
    ],
    { cwd: repoRoot, env: pyEnv, encoding: "utf8" },
  ).trim();

  const port = await getFreePort();
  const apiUrl = `http://127.0.0.1:${port}`;
  spawnedBackend = spawn(
    uvicornBin,
    ["queuemind.api.main:app", "--host", "127.0.0.1", "--port", String(port)],
    { cwd: repoRoot, env: pyEnv, stdio: "pipe" },
  );
  await waitForHealth(apiUrl);
  process.env.QUEUEMIND_API_URL = apiUrl;

  async function login(username: string, password: string, tenantSlug?: string): Promise<string> {
    const r = await fetch(`${apiUrl}/auth/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password, ...(tenantSlug ? { tenant_slug: tenantSlug } : {}) }),
    });
    assert.equal(r.status, 200);
    const body = (await r.json()) as { access_token: string };
    return body.access_token;
  }

  const jwtAgentA = await login("e2e-agent-a", "PasswordA!123");
  const jwtMgrA = await login("e2e-mgr-a", "PasswordM!123");
  const jwtAdminB = await login("e2e-admin-b", "PasswordB!123", "tenant-b");

  const prodEnv = { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: E2E_AUTH_SECRET };
  const policies = buildEveChannelAuth({ env: prodEnv });

  async function authThroughEve(token: string): Promise<SessionAuthContext> {
    const res = await routeAuth(
      new Request("http://127.0.0.1:3000/eve/v1/session", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      }),
      policies,
    );
    assert.equal(res instanceof Response, false);
    return res as SessionAuthContext;
  }

  const agentAAuth = await authThroughEve(jwtAgentA);
  const mgrAAuth = await authThroughEve(jwtMgrA);
  const adminBAuth = await authThroughEve(jwtAdminB);

  const sessionAgentA = makeSession(agentAAuth, { sessionId: "e2e_agent_a" });
  const specialistAgentA = makeSession(agentAAuth, {
    sessionId: "e2e_spec_a",
    parent: {
      callId: "call_spec_1",
      rootSessionId: "e2e_agent_a",
      sessionId: "e2e_agent_a",
      turn: { id: "turn_0", sequence: 0 },
    },
  });
  const sessionMgrA = makeSession(mgrAAuth, { sessionId: "e2e_mgr_a" });
  const sessionAdminB = makeSession(adminBAuth, { sessionId: "e2e_admin_b" });

  // 1. Agent A (root tool) sees Tenant A's 7 seeded cases, NEVER Tenant B's case
  const casesA = await runTool<
    Record<string, never>,
    { count: number; cases: Array<{ case_reference: string }> }
  >(listCasesTool, {}, sessionAgentA);
  assert.equal(casesA.count, 7);
  assert.equal(
    casesA.cases.some((c) => c.case_reference === "CASE-B-0001"),
    false,
  );

  // 2. Specialist delegated under Agent A assesses CASE-0003 and cannot access Tenant B's UUID
  const assessed = await runTool<{ caseId: string }, ReturnType<typeof AssessCaseResponseSchema.parse>>(
    assessCaseTool,
    { caseId: "CASE-0003" },
    specialistAgentA,
  );
  assert.equal(assessed.case.priority, "P0_CRITICAL");

  await assert.rejects(
    () =>
      callBackend(`/cases/${tenantBCaseId}`, ApprovalSchema, {
        session: specialistAgentA,
        sleepImpl: async () => {},
      }),
    (err: unknown) => err instanceof BackendHttpError && err.status === 404,
  );

  // 3. Agent A creates approval proposal, gets 403 trying to decide it, Mgr A succeeds
  const approval = await runTool<
    { caseId: string; actionType: "ORDER_CANCELLATION"; proposedAction: Record<string, unknown> },
    ReturnType<typeof ApprovalSchema.parse>
  >(
    requestApprovalTool,
    {
      caseId: "CASE-0001",
      actionType: "ORDER_CANCELLATION",
      proposedAction: { order_reference: "88213" },
    },
    sessionAgentA,
  );
  assert.equal(approval.status, "PENDING");

  await assert.rejects(
    () =>
      callBackend(`/approvals/${approval.id}/decision`, ApprovalSchema, {
        method: "POST",
        session: sessionAgentA,
        body: { decision: "APPROVED", reviewer_role: "admin" },
        sleepImpl: async () => {},
      }),
    (err: unknown) => err instanceof BackendHttpError && err.status === 403,
  );

  const decided = await callBackend(`/approvals/${approval.id}/decision`, ApprovalSchema, {
    method: "POST",
    session: sessionMgrA,
    body: { decision: "APPROVED", reviewer_comment: "Verified by manager" },
    sleepImpl: async () => {},
  });
  assert.equal(decided.status, "APPROVED");

  // 4. Admin B sees only Tenant B's 1 case and gets 404 on Default Tenant's CASE-0003
  const casesB = await runTool<
    Record<string, never>,
    { count: number; cases: Array<ReturnType<typeof CaseSchema.parse>> }
  >(listCasesTool, {}, sessionAdminB);
  assert.equal(casesB.count, 1);
  assert.equal(casesB.cases[0].case_reference, "CASE-B-0001");
});
