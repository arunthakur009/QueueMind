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
import type { z } from "zod";

import { buildEveChannelAuth, clearVerifiedTokenVault } from "../agent/lib/auth.ts";
import {
  BackendHttpError,
  CaseDetailResponseSchema,
  ResponseDraftSchema,
  callBackend,
  resetBackendAuthCache,
  type ResponseDraft,
  type VerificationFinding,
} from "../agent/lib/backend.ts";
import getCaseDetailsTool from "../agent/subagents/response_drafting_specialist/tools/get_case_details.ts";
import saveResponseDraftTool from "../agent/subagents/response_drafting_specialist/tools/save_response_draft.ts";
import verifyRefundTool from "../agent/subagents/response_drafting_specialist/tools/verify_refund_status.ts";
import { resolvePythonRuntime } from "./python_env.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const AGENT_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(AGENT_ROOT, "..");
const AUTH_SECRET = "response-specialist-secret-xyz-1234567890";
const ORIGINAL_ENV = { ...process.env };

let spawnedBackend: ChildProcess | null = null;
let tempDbPath: string | null = null;

async function getFreePort(): Promise<number> {
  return await new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      if (addr && typeof addr === "object") {
        const { port } = addr;
        srv.close(() => resolve(port));
      } else {
        reject(new Error("Failed to allocate port"));
      }
    });
  });
}

async function waitForHealth(baseUrl: string, timeoutMs = 15_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${baseUrl}/health`);
      if (res.ok) return;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`Timed out waiting for FastAPI backend at ${baseUrl}`);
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
  tool: { execute?: (input: TInput, ctx: never) => unknown },
  input: TInput,
  session: SessionContext["session"],
): Promise<TOutput> {
  assert.ok(tool.execute, "Tool must define execute handler");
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
    try {
      fs.unlinkSync(tempDbPath);
    } catch {
      // ignore cleanup
    }
  }
  tempDbPath = null;
});

test("response_drafting_specialist inventory excludes refund/cancel/approval-decision execution tools", () => {
  const toolsDir = path.join(AGENT_ROOT, "agent", "subagents", "response_drafting_specialist", "tools");
  const files = fs.readdirSync(toolsDir).filter((f) => f.endsWith(".ts")).sort();
  assert.deepEqual(files, [
    "get_case_details.ts",
    "get_case_history.ts",
    "list_response_drafts.ts",
    "save_response_draft.ts",
    "validate_response_draft.ts",
    "verify_installation_history.ts",
    "verify_order_record.ts",
    "verify_refund_status.ts",
    "verify_service_history.ts",
  ]);
});

test("response_drafting_specialist saves grounded draft via Eve JWT and blocks fabricated evidence", async () => {
  const port = await getFreePort();
  tempDbPath = path.join(os.tmpdir(), `queuemind-s3-resp-${Date.now()}.db`);
  const { repoRoot, pythonBin } = resolvePythonRuntime();
  const apiUrl = `http://127.0.0.1:${port}`;

  const env = {
    ...process.env,
    QUEUEMIND_ENV: "development",
    QUEUEMIND_DATABASE_URL: `sqlite:///${tempDbPath}`,
    QUEUEMIND_AUTH_SECRET: AUTH_SECRET,
    QUEUEMIND_API_URL: apiUrl,
    S3_RESP_PASS: "Password123!",
  };

  execFileSync(pythonBin, ["-m", "scripts.init_db"], { cwd: repoRoot, env, stdio: "pipe" });
  execFileSync(pythonBin, ["-m", "scripts.seed"], { cwd: repoRoot, env, stdio: "pipe" });
  execFileSync(
    pythonBin,
    [
      "-m",
      "scripts.create_user",
      "--username",
      "s3-agent",
      "--display-name",
      "Stage 3 Test Agent",
      "--role",
      "support_agent",
      "--password-env",
      "S3_RESP_PASS",
    ],
    { cwd: repoRoot, env, stdio: "pipe" },
  );

  spawnedBackend = spawn(
    pythonBin,
    ["-m", "uvicorn", "queuemind.api.main:app", "--host", "127.0.0.1", "--port", String(port)],
    { cwd: repoRoot, env, stdio: "pipe" },
  );

  await waitForHealth(apiUrl);
  process.env.QUEUEMIND_API_URL = apiUrl;
  process.env.QUEUEMIND_AUTH_SECRET = AUTH_SECRET;

  const tokRes = await fetch(`${apiUrl}/auth/token`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "s3-agent", password: "Password123!" }),
  });
  assert.equal(tokRes.status, 200);
  const { access_token: jwt } = (await tokRes.json()) as { access_token: string };

  const policies = buildEveChannelAuth({
    env: { QUEUEMIND_ENV: "production", QUEUEMIND_AUTH_SECRET: AUTH_SECRET },
  });
  const auth = await routeAuth(
    new Request("http://127.0.0.1:3000/eve/v1/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${jwt}` },
    }),
    policies,
  );
  assert.equal(auth instanceof Response, false);

  const subSession = makeSpecialistSession(auth as SessionAuthContext, {
    sessionId: "s3_resp_sub",
    rootSessionId: "s3_resp_root",
  });

  const detail = await runTool<{ caseId: string }, z.infer<typeof CaseDetailResponseSchema>>(
    getCaseDetailsTool,
    { caseId: "CASE-0004" },
    subSession,
  );
  const verif = await runTool<{ caseId: string }, VerificationFinding>(
    verifyRefundTool,
    { caseId: "CASE-0004" },
    subSession,
  );
  const firstMsgId = detail.messages[0]!.message.id;

  // 1. Valid grounded draft succeeds & enters PENDING_APPROVAL
  const saved = await runTool<Record<string, unknown>, ResponseDraft>(
    saveResponseDraftTool as never,
    {
      caseId: "CASE-0004",
      language: "en",
      intentSummary: "Clarify refund processing vs bank settlement for #778899",
      customerSentiment: "FRUSTRATED",
      responseText:
        "Thank you for contacting us about #778899. Our internal verification cannot confirm bank receipt yet; a manager is reviewing.",
      responseType: "REFUND_PROPOSAL",
      evidenceReferences: [
        {
          ref_id: "case:CASE-0004",
          provenance: "ai_inference",
          source_label: "Case",
          summary: "CASE-0004",
          is_mock_source: false,
        },
        {
          ref_id: `msg:${firstMsgId}`,
          provenance: "customer_reported",
          source_label: "Message",
          summary: "Refund missing",
          is_mock_source: false,
        },
        {
          ref_id: "verification:refund",
          provenance: "unverified_external_claim",
          source_label: verif.evidence_source,
          summary: verif.evidence_summary,
          is_mock_source: verif.is_mock_source,
        },
      ],
      claims: [],
      requiresHumanReview: true,
      requiresApproval: true,
      safetyEscalation: false,
      missingInformation: verif.missing_information,
      confidence: 0.75,
      modelMetadata: {},
    },
    subSession,
  );
  assert.equal(saved.status, "PENDING_APPROVAL");
  assert.ok(saved.approval_id);

  // 2. Fabricated evidence reference rejected with 422
  await assert.rejects(
    async () =>
      await runTool(
        saveResponseDraftTool as never,
        {
          caseId: "CASE-0004",
          language: "en",
          intentSummary: "Fake ref test",
          customerSentiment: "CONCERNED",
          responseText: "Checking refund.",
          responseType: "STATUS_UPDATE",
          evidenceReferences: [
            {
              ref_id: "verification:fake_bank_receipt",
              provenance: "verified_company_record",
              source_label: "Fake",
              summary: "Invented ref",
              is_mock_source: false,
            },
          ],
          claims: [],
          requiresHumanReview: true,
          requiresApproval: true,
          safetyEscalation: false,
          missingInformation: [],
          confidence: 0.8,
          modelMetadata: {},
        },
        subSession,
      ),
    (err: unknown) => err instanceof BackendHttpError && err.status === 422,
  );

  const fetched = await callBackend(
    `/cases/CASE-0004/drafts/${saved.draft_id}`,
    ResponseDraftSchema,
    { session: subSession },
  );
  assert.equal(fetched.draft_id, saved.draft_id);
});
