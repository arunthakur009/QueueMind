import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { afterEach, test } from "node:test";
import type { SessionAuthContext, SessionContext } from "eve/context";
import { routeAuth } from "eve/channels/auth";

import { buildEveChannelAuth, clearVerifiedTokenVault } from "../agent/lib/auth.ts";
import {
  ApprovalSchema,
  BackendHttpError,
  callBackend,
  resetBackendAuthCache,
} from "../agent/lib/backend.ts";
import requestApprovalTool from "../agent/tools/request_action_approval.ts";

const HITL_TEST_SECRET = "hitl-stage6-hmac-secret-at-least-32-chars-ok!";
const ORIGINAL_ENV = { ...process.env };

let backendProc: ChildProcess | null = null;
let tempDb: string | null = null;

async function getFreePort(): Promise<number> {
  return await new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      if (!addr || typeof addr === "string") {
        server.close(() => reject(new Error("Port allocation failed")));
        return;
      }
      server.close(() => resolve(addr.port));
    });
  });
}

async function waitForHealth(apiUrl: string): Promise<void> {
  const deadline = Date.now() + 15_000;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${apiUrl}/health`);
      if (res.ok) return;
    } catch {
      // retry until ready
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`Backend did not become healthy at ${apiUrl}`);
}

function makeSession(auth: SessionAuthContext, sessionId: string): SessionContext["session"] {
  return {
    id: sessionId,
    auth: { current: auth, initiator: auth },
    turn: { id: "turn_0", sequence: 0 },
  };
}

afterEach(() => {
  clearVerifiedTokenVault();
  resetBackendAuthCache();
  for (const key of Object.keys(process.env)) {
    if (!(key in ORIGINAL_ENV)) delete process.env[key];
  }
  Object.assign(process.env, ORIGINAL_ENV);
  if (backendProc && !backendProc.killed) {
    backendProc.kill("SIGTERM");
    backendProc = null;
  }
  if (tempDb && fs.existsSync(tempDb)) {
    fs.rmSync(tempDb, { force: true });
    tempDb = null;
  }
});

test("HITL lifecycle: proposal -> Eve always() gate -> PENDING -> decision guards -> idempotent execution", async () => {
  const repoRoot = path.resolve(process.cwd(), "..");
  const pythonBin = path.join(repoRoot, ".venv", "bin", "python");
  const uvicornBin = path.join(repoRoot, ".venv", "bin", "uvicorn");

  tempDb = path.join(os.tmpdir(), `queuemind_hitl_${Date.now()}.db`);
  const env = {
    ...process.env,
    QUEUEMIND_ENV: "test",
    QUEUEMIND_DATABASE_URL: `sqlite:///${tempDb}`,
    QUEUEMIND_AUTH_SECRET: HITL_TEST_SECRET,
    QUEUEMIND_RATE_LIMIT_REQUESTS: "2000",
    QUEUEMIND_AUTH_RATE_LIMIT_REQUESTS: "200",
    HITL_AGENT_PASS: "AgentPass123!",
    HITL_MGR_PASS: "ManagerPass123!",
  };

  execFileSync(pythonBin, ["-m", "scripts.init_db"], { cwd: repoRoot, env, stdio: "pipe" });
  execFileSync(pythonBin, ["-m", "scripts.seed"], { cwd: repoRoot, env, stdio: "pipe" });
  execFileSync(
    pythonBin,
    [
      "-m",
      "scripts.create_user",
      "--username",
      "hitl_agent",
      "--display-name",
      "HITL Agent",
      "--role",
      "support_agent",
      "--password-env",
      "HITL_AGENT_PASS",
    ],
    { cwd: repoRoot, env, stdio: "pipe" },
  );
  execFileSync(
    pythonBin,
    [
      "-m",
      "scripts.create_user",
      "--username",
      "hitl_manager",
      "--display-name",
      "HITL Manager",
      "--role",
      "support_manager",
      "--password-env",
      "HITL_MGR_PASS",
    ],
    { cwd: repoRoot, env, stdio: "pipe" },
  );

  const port = await getFreePort();
  const apiUrl = `http://127.0.0.1:${port}`;
  backendProc = spawn(
    uvicornBin,
    ["queuemind.api.main:app", "--host", "127.0.0.1", "--port", String(port)],
    { cwd: repoRoot, env, stdio: "pipe" },
  );
  await waitForHealth(apiUrl);

  process.env.QUEUEMIND_API_URL = apiUrl;
  process.env.QUEUEMIND_AUTH_SECRET = HITL_TEST_SECRET;

  const login = async (username: string, password: string): Promise<string> => {
    const res = await fetch(`${apiUrl}/auth/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    assert.equal(res.status, 200);
    const data = (await res.json()) as { access_token: string };
    return data.access_token;
  };

  const agentJwt = await login("hitl_agent", "AgentPass123!");
  const mgrJwt = await login("hitl_manager", "ManagerPass123!");

  // 1. Verify Eve tool approval gate is configured as always()
  assert.ok(requestApprovalTool.approval);

  // 2. Authenticate via Eve channel auth and execute request_action_approval tool,
  //    which ONLY persists a PENDING approval record in FastAPI (no execution!).
  const policies = buildEveChannelAuth({
    env: { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: HITL_TEST_SECRET },
  });
  const authResult = await routeAuth(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${agentJwt}` },
    }),
    policies,
  );
  assert.equal(authResult instanceof Response, false);
  const agentSession = makeSession(authResult as SessionAuthContext, "sess-hitl-1");

  const created = await (
    requestApprovalTool.execute as (input: unknown, ctx: never) => Promise<unknown>
  )(
    {
      caseId: "CASE-0004",
      actionType: "REFUND_EXECUTION",
      proposedAction: { amount: 2499, currency: "INR" },
    },
    { session: agentSession } as never,
  );
  const approval = ApprovalSchema.parse(created);
  assert.equal(approval.status, "PENDING");
  assert.equal(approval.reviewed_by, null);

  // 3. No executions exist yet, and executing a PENDING approval MUST fail with 409 Conflict
  const execBefore = await fetch(`${apiUrl}/cases/CASE-0004/executions`, {
    headers: { Authorization: `Bearer ${agentJwt}` },
  });
  assert.deepEqual(await execBefore.json(), []);

  const execPending = await fetch(`${apiUrl}/approvals/${approval.id}/execute`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${mgrJwt}`,
      "Idempotency-Key": "exec-pending-1",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ timeout_seconds: 5 }),
  });
  assert.equal(execPending.status, 409);

  // 4. Support agent cannot decide approval (403 Forbidden)
  const agentDecide = await fetch(`${apiUrl}/approvals/${approval.id}/decision`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${agentJwt}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ decision: "APPROVED" }),
  });
  assert.equal(agentDecide.status, 403);

  // 5. Manager approves, then executes atomically with idempotency
  const mgrApprove = await fetch(`${apiUrl}/approvals/${approval.id}/decision`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${mgrJwt}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ decision: "APPROVED", reviewer_comment: "Verified refund record" }),
  });
  assert.equal(mgrApprove.status, 200);
  const approvedBody = (await mgrApprove.json()) as { status: string; reviewed_by: string };
  assert.equal(approvedBody.status, "APPROVED");
  assert.equal(approvedBody.reviewed_by, "hitl_manager");

  const execFirst = await fetch(`${apiUrl}/approvals/${approval.id}/execute`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${mgrJwt}`,
      "Idempotency-Key": "exec-approved-1",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ timeout_seconds: 5 }),
  });
  assert.equal(execFirst.status, 200);
  const firstOutcome = (await execFirst.json()) as { status: string; deduplicated: boolean };
  assert.equal(firstOutcome.status, "EXECUTION_SUCCEEDED");
  assert.equal(firstOutcome.deduplicated, false);

  // Duplicate execution replay returns deduplicated: true
  const execReplay = await fetch(`${apiUrl}/approvals/${approval.id}/execute`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${mgrJwt}`,
      "Idempotency-Key": "exec-approved-1",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ timeout_seconds: 5 }),
  });
  assert.equal(execReplay.status, 200);
  assert.equal(((await execReplay.json()) as { deduplicated: boolean }).deduplicated, true);

  // 6. Unauthenticated Eve tool execution rejects with error / BackendHttpError protection
  await assert.rejects(
    async () =>
      await callBackend("/queue", ApprovalSchema, {
        session: { id: "anon", auth: { current: null, initiator: null }, turn: { id: "t", sequence: 0 } },
      }),
    (err: unknown) => err instanceof Error || err instanceof BackendHttpError,
  );
});
