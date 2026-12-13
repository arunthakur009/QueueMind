import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { afterEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import { routeAuth } from "eve/channels/auth";
import type { SessionAuthContext, SessionContext } from "eve/context";

import { buildEveChannelAuth, clearVerifiedTokenVault } from "../agent/lib/auth.ts";
import {
  BackendHttpError,
  resetBackendAuthCache,
  type VerificationFinding,
} from "../agent/lib/backend.ts";
import { resolveModelSelectionFromEnv } from "../agent/lib/model.ts";
import verifyInstallationTool from "../agent/subagents/verification_specialist/tools/verify_installation_history.ts";
import verifyOrderTool from "../agent/subagents/verification_specialist/tools/verify_order_record.ts";
import verifyRefundTool from "../agent/subagents/verification_specialist/tools/verify_refund_status.ts";
import verifyServiceHistoryTool from "../agent/subagents/verification_specialist/tools/verify_service_history.ts";
import getCaseDetailsTool from "../agent/subagents/verification_specialist/tools/get_case_details.ts";
import { resolvePythonRuntime } from "./python_env.ts";

const TEST_AUTH_SECRET = "verification-specialist-test-secret-32-chars!!";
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
      // retry until FastAPI is ready
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`Timed out waiting for FastAPI backend at ${apiUrl}`);
}

function makeSpecialistSession(
  auth: SessionAuthContext,
  opts: { sessionId: string; rootSessionId: string },
): SessionContext["session"] {
  return {
    id: opts.sessionId,
    auth: { current: auth, initiator: auth },
    turn: { id: "turn_0", sequence: 0 },
    parent: {
      callId: `call_${opts.sessionId}`,
      rootSessionId: opts.rootSessionId,
      sessionId: opts.rootSessionId,
      turn: { id: "turn_0", sequence: 0 },
    },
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

test("verification_specialist exposes strictly read-only verification and lookup tools", () => {
  const testDir = path.dirname(fileURLToPath(import.meta.url));
  const toolsDir = path.resolve(
    testDir,
    "../agent/subagents/verification_specialist/tools",
  );
  const files = fs.readdirSync(toolsDir).sort();
  assert.deepEqual(files, [
    "get_case_details.ts",
    "verify_installation_history.ts",
    "verify_order_record.ts",
    "verify_refund_status.ts",
    "verify_service_history.ts",
  ]);
});

test("verification_specialist executes all 4 domains with Eve JWT delegation, mock disclosure, and tenant isolation", async () => {
  const { repoRoot, pythonBin } = resolvePythonRuntime();
  tempDbPath = path.join(os.tmpdir(), `queuemind_verify_spec_${Date.now()}.db`);
  const dbUrl = `sqlite:///${tempDbPath}`;
  const pyEnv = {
    ...process.env,
    QUEUEMIND_ENV: "development",
    QUEUEMIND_DATABASE_URL: dbUrl,
    QUEUEMIND_AUTH_SECRET: TEST_AUTH_SECRET,
    QUEUEMIND_RATE_LIMIT_REQUESTS: "2000",
    QUEUEMIND_AUTH_RATE_LIMIT_REQUESTS: "200",
  };

  execFileSync(pythonBin, ["-m", "scripts.init_db"], { cwd: repoRoot, env: pyEnv, stdio: "pipe" });
  execFileSync(pythonBin, ["-m", "scripts.seed"], { cwd: repoRoot, env: pyEnv, stdio: "pipe" });

  // Seed extra verified/contradicted/service cases + Tenant B operator & confidential case
  const seedScript = `
from datetime import datetime, timezone, timedelta
from uuid import uuid4
from queuemind.db.session import DEFAULT_TENANT_ID, create_db_engine, create_session_factory
from queuemind.db.models import (
    Approval,
    Case,
    CaseMessage,
    ComplaintMessage,
    Customer,
    CustomerIdentity,
    ExternalActionExecution,
    Tenant,
)
from queuemind.enums import (
    ApprovalStatus,
    CaseCategory,
    CaseStatus,
    Channel,
    ExternalActionStatus,
    Priority,
    RelationshipType,
    UserRole,
)
from queuemind.security.users import create_user

engine = create_db_engine()
factory = create_session_factory(engine)
with factory() as session:
    create_user(
        session,
        username="verify-agent-a",
        display_name="Verify Agent A",
        password="PasswordA!123",
        role=UserRole.SUPPORT_AGENT,
    )
    tenant_b = Tenant(id=uuid4(), slug="tenant-b", name="Tenant B", is_active=True)
    session.add(tenant_b)
    session.flush()
    create_user(
        session,
        tenant_id=tenant_b.id,
        username="verify-admin-b",
        display_name="Verify Admin B",
        password="PasswordB!123",
        role=UserRole.ADMIN,
    )

    now = datetime.now(timezone.utc)
    def add_case(tenant_id, ref, text, category=CaseCategory.GENERAL, order_ref="ORD-99", meta=None, customer_id=None):
        if customer_id is None:
            c = Customer(tenant_id=tenant_id, display_name=f"Customer {ref}")
            session.add(c)
            session.flush()
            session.add(CustomerIdentity(customer_id=c.id, channel=Channel.EMAIL, external_identifier=f"{ref.lower()}@example.com", verified=True))
            session.flush()
            customer_id = c.id
        msg = ComplaintMessage(
            tenant_id=tenant_id,
            channel=Channel.EMAIL,
            customer_id=customer_id,
            sender_name=f"Sender {ref}",
            raw_text=text,
            received_at=now,
            metadata_=meta or {},
        )
        session.add(msg)
        session.flush()
        case = Case(
            tenant_id=tenant_id,
            case_reference=ref,
            customer_id=customer_id,
            title=f"Title {ref}",
            description=text,
            category=category,
            status=CaseStatus.NEW,
            priority=Priority.P3_NORMAL,
            order_reference=order_ref,
            latest_customer_request=text,
            first_received_at=now,
            last_received_at=now,
        )
        session.add(case)
        session.flush()
        session.add(CaseMessage(case_id=case.id, message_id=msg.id, relationship_type=RelationshipType.PRIMARY))
        return case, customer_id

    add_case(
        DEFAULT_TENANT_ID,
        "CASE-V-ORD",
        "My order #88901 was never delivered!",
        CaseCategory.DELIVERY,
        "88901",
        {"mock_order_record": {"order_reference": "88901", "delivery_status": "delivered", "delivered_at": "2025-05-09T14:20:00Z"}},
    )
    refund_case, _ = add_case(
        DEFAULT_TENANT_ID,
        "CASE-V-REF",
        "Check if mock refund processed for #88902",
        CaseCategory.REFUND,
        "88902",
    )
    app = Approval(
        tenant_id=DEFAULT_TENANT_ID,
        case_id=refund_case.id,
        action_type="refund_execution",
        proposed_action={"order_reference": "88902", "amount": 999},
        status=ApprovalStatus.APPROVED,
        requested_by="verify-agent-a",
        reviewed_by="verify-mgr",
    )
    session.add(app)
    session.flush()
    session.add(
        ExternalActionExecution(
            tenant_id=DEFAULT_TENANT_ID,
            case_id=refund_case.id,
            approval_id=app.id,
            action_type="refund_execution",
            adapter_name="payment_refund",
            idempotency_key="idem-node-v-ref",
            status=ExternalActionStatus.EXECUTION_SUCCEEDED,
            request_payload={"order_reference": "88902"},
            response_payload={"external_reference": "MOCK-PAY-88902", "real_side_effect": False},
            initiated_by="verify-mgr",
            completed_at=now,
        )
    )
    add_case(
        DEFAULT_TENANT_ID,
        "CASE-V-INST",
        "Technician demanded extra cash during installation!",
        CaseCategory.INSTALLATION,
        "88903",
        {"mock_installation_record": {"status": "completed", "technician_id": "TECH-7", "official_fee": 0.0, "completed_at": "2025-05-08T10:00:00Z"}},
    )
    old_srv, srv_cust = add_case(
        DEFAULT_TENANT_ID,
        "CASE-V-SRV-OLD",
        "Prior motor replacement ticket.",
        CaseCategory.PRODUCT_DEFECT,
        "88904",
    )
    old_srv.first_received_at = old_srv.first_received_at - timedelta(days=14)
    old_srv.last_received_at = old_srv.last_received_at - timedelta(days=14)
    add_case(
        DEFAULT_TENANT_ID,
        "CASE-V-SRV",
        "This unit is brand new and was never serviced before!",
        CaseCategory.PRODUCT_DEFECT,
        "88905",
        customer_id=srv_cust,
    )
    add_case(
        tenant_b.id,
        "CASE-B-VERIFY",
        "Confidential Tenant B verification case",
        CaseCategory.GENERAL,
        "B-100",
    )
    session.commit()
`;
  execFileSync(pythonBin, ["-c", seedScript], { cwd: repoRoot, env: pyEnv, stdio: "pipe" });

  const port = await getFreePort();
  const apiUrl = `http://127.0.0.1:${port}`;
  spawnedBackend = spawn(
    pythonBin,
    ["-m", "uvicorn", "queuemind.api.main:app", "--host", "127.0.0.1", "--port", String(port)],
    { cwd: repoRoot, env: pyEnv, stdio: "pipe" },
  );
  await waitForHealth(apiUrl);

  process.env.QUEUEMIND_API_URL = apiUrl;
  delete process.env.QUEUEMIND_EVAL_BACKEND_TOKEN;
  delete process.env.QUEUEMIND_BACKEND_TOKEN;

  async function login(username: string, password: string, tenantSlug?: string): Promise<string> {
    const res = await fetch(`${apiUrl}/auth/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password, ...(tenantSlug ? { tenant_slug: tenantSlug } : {}) }),
    });
    assert.equal(res.status, 200);
    const json = (await res.json()) as { access_token: string };
    return json.access_token;
  }

  const jwtAgentA = await login("verify-agent-a", "PasswordA!123");
  const jwtAdminB = await login("verify-admin-b", "PasswordB!123", "tenant-b");

  const prodPolicies = buildEveChannelAuth({
    env: { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: TEST_AUTH_SECRET },
  });

  async function authSession(token: string): Promise<SessionAuthContext> {
    const res = await routeAuth(
      new Request("http://127.0.0.1:4274/sessions", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      }),
      prodPolicies,
    );
    assert.equal(res instanceof Response, false);
    return res as SessionAuthContext;
  }

  const specialistA = makeSpecialistSession(await authSession(jwtAgentA), {
    sessionId: "spec_verify_a",
    rootSessionId: "root_a",
  });
  const specialistB = makeSpecialistSession(await authSession(jwtAdminB), {
    sessionId: "spec_verify_b",
    rootSessionId: "root_b",
  });

  // 1. Order verification (contradicted mock record + unavailable CASE-0001)
  const ordContradicted = await runTool<{ caseId: string }, VerificationFinding>(
    verifyOrderTool,
    { caseId: "CASE-V-ORD" },
    specialistA,
  );
  assert.equal(ordContradicted.status, "contradicted");
  assert.equal(ordContradicted.verification_type, "order");
  assert.equal(ordContradicted.is_mock_source, true);
  assert.equal(ordContradicted.source_mode, "mock_adapter");
  assert.ok(ordContradicted.evidence_timestamp);

  const ordUnavailable = await runTool<{ caseId: string }, VerificationFinding>(
    verifyOrderTool,
    { caseId: "CASE-0001" },
    specialistA,
  );
  assert.equal(ordUnavailable.status, "unavailable");
  assert.equal(ordUnavailable.is_mock_source, false);
  assert.ok(ordUnavailable.missing_information.includes("oms_order_record"));

  // 2. Refund verification (mock verified execution with bank caveat + Mohit unverified CASE-0004)
  const refVerified = await runTool<{ caseId: string }, VerificationFinding>(
    verifyRefundTool,
    { caseId: "CASE-V-REF" },
    specialistA,
  );
  assert.equal(refVerified.status, "verified");
  assert.equal(refVerified.is_mock_source, true);
  assert.ok(refVerified.evidence_summary.toLowerCase().includes("cannot confirm bank account receipt"));
  assert.ok(refVerified.limitations.some((l) => l.toLowerCase().includes("bank account")));

  const refMohit = await runTool<{ caseId: string }, VerificationFinding>(
    verifyRefundTool,
    { caseId: "CASE-0004" },
    specialistA,
  );
  assert.equal(refMohit.status, "unverified");
  assert.equal(refMohit.is_mock_source, true);
  assert.ok(refMohit.evidence_summary.toLowerCase().includes("cannot confirm bank receipt"));

  // 3. Installation verification (contradicted fee claim + unavailable CASE-0005)
  const instContradicted = await runTool<{ caseId: string }, VerificationFinding>(
    verifyInstallationTool,
    { caseId: "CASE-V-INST" },
    specialistA,
  );
  assert.equal(instContradicted.status, "contradicted");
  assert.equal(instContradicted.is_mock_source, true);

  const instMissing = await runTool<{ caseId: string }, VerificationFinding>(
    verifyInstallationTool,
    { caseId: "CASE-0005" },
    specialistA,
  );
  assert.equal(instMissing.status, "unavailable");
  assert.ok(instMissing.missing_information.includes("technician_id"));

  // 4. Service history verification (SQL prior case contradiction + CASE-0002 unverified identity + read-only lookup)
  const srvContradicted = await runTool<{ caseId: string }, VerificationFinding>(
    verifyServiceHistoryTool,
    { caseId: "CASE-V-SRV" },
    specialistA,
  );
  assert.equal(srvContradicted.status, "contradicted");
  assert.equal(srvContradicted.source_mode, "internal_case_database");
  assert.equal(srvContradicted.is_mock_source, false);
  assert.ok(srvContradicted.evidence_summary.includes("CASE-V-SRV-OLD"));
  assert.equal(JSON.stringify(srvContradicted).includes("CASE-B-VERIFY"), false);

  const srvUnverified = await runTool<{ caseId: string }, VerificationFinding>(
    verifyServiceHistoryTool,
    { caseId: "CASE-0002" },
    specialistA,
  );
  assert.equal(srvUnverified.status, "unverified");

  const detailsA = await runTool<{ caseId: string }, { case: { case_reference: string } }>(
    getCaseDetailsTool,
    { caseId: "CASE-0004" },
    specialistA,
  );
  assert.equal(detailsA.case.case_reference, "CASE-0004");

  // 5. Security: zero raw JWT leakage in outputs and cross-tenant 404 isolation
  const serializedOutputs = JSON.stringify([
    ordContradicted,
    refVerified,
    refMohit,
    instContradicted,
    instMissing,
    srvContradicted,
    srvUnverified,
  ]);
  assert.equal(serializedOutputs.includes(jwtAgentA), false);

  await assert.rejects(
    () => runTool(verifyRefundTool, { caseId: "CASE-0004" }, specialistB),
    (err: unknown) => err instanceof BackendHttpError && err.status === 404,
  );
  await assert.rejects(
    () => runTool(verifyOrderTool, { caseId: "CASE-0001" }, specialistB),
    (err: unknown) => err instanceof BackendHttpError && err.status === 404,
  );
});

test("mock model driver delegates verification requests strictly to verification_specialist without mutating state", async () => {
  const selection = await resolveModelSelectionFromEnv({ QUEUEMIND_USE_MOCK_MODEL: "1" });
  const driver =
    typeof selection === "object" && "model" in selection && typeof selection.model !== "string"
      ? (selection.model as unknown as {
          doGenerate: (opts: unknown) => Promise<{
            content: Array<{ type: string; toolName?: string }>;
          }>;
        })
      : null;
  assert.ok(driver, "Expected mock model instance");

  const rootStep = await driver.doGenerate({
    prompt: [
      {
        role: "user",
        content: [{ type: "text", text: "Verify Mohit Jain CASE-0004 refund record." }],
      },
    ],
    tools: [
      { type: "function", name: "verification_specialist" },
      { type: "function", name: "get_case_details" },
    ],
  });
  const rootToolCalls = rootStep.content.filter((part) => part.type === "tool-call");
  assert.equal(rootToolCalls[0]?.toolName, "verification_specialist");

  const specialistStep = await driver.doGenerate({
    prompt: [
      {
        role: "user",
        content: [{ type: "text", text: "Verify refund record and bank receipt proof for CASE-0004" }],
      },
    ],
    tools: [
      { type: "function", name: "verify_refund_status" },
      { type: "function", name: "verify_order_record" },
      { type: "function", name: "get_case_details" },
    ],
  });
  const specToolCalls = specialistStep.content.filter((part) => part.type === "tool-call");
  assert.equal(specToolCalls[0]?.toolName, "verify_refund_status");
});
