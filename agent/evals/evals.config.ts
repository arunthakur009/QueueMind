import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

import { defineEvalConfig } from "eve/evals";

interface EvalSetupContext {
  backendProc: ChildProcess;
  dbPath: string;
  apiUrl: string;
}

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
      const { port } = addr;
      server.close(() => resolve(port));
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
      // retry until server is ready
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`Timed out waiting for QueueMind FastAPI backend at ${apiUrl}`);
}

export default defineEvalConfig({
  timeoutMs: 30_000,
  async setup(): Promise<EvalSetupContext> {
    const repoRoot = path.resolve(process.cwd(), "..");
    const venvDir = path.join(repoRoot, ".venv", "bin");
    const pythonBin = path.join(venvDir, "python");
    const uvicornBin = path.join(venvDir, "uvicorn");

    const dbPath = path.join(os.tmpdir(), `queuemind_eve_eval_${Date.now()}.db`);
    const dbUrl = `sqlite:///${dbPath}`;
    const evalAuthSecret = `eval-secret-${Date.now()}-0123456789abcdef0123456789`;
    const evalServicePassword = `eval-pass-${Date.now()}-987654321`;
    const env = {
      ...process.env,
      QUEUEMIND_ENV: "test",
      QUEUEMIND_DATABASE_URL: dbUrl,
      QUEUEMIND_AUTH_SECRET: evalAuthSecret,
      QUEUEMIND_RATE_LIMIT_REQUESTS: "2000",
      QUEUEMIND_AUTH_RATE_LIMIT_REQUESTS: "200",
      QUEUEMIND_EVAL_SERVICE_PASS: evalServicePassword,
    };

    execFileSync(pythonBin, ["-m", "scripts.init_db"], { cwd: repoRoot, env, stdio: "pipe" });
    execFileSync(pythonBin, ["-m", "scripts.seed"], { cwd: repoRoot, env, stdio: "pipe" });
    execFileSync(
      pythonBin,
      [
        "-m",
        "scripts.create_user",
        "--username",
        "eve-eval-agent",
        "--display-name",
        "Eve Eval Service Account",
        "--role",
        "support_agent",
        "--password-env",
        "QUEUEMIND_EVAL_SERVICE_PASS",
      ],
      { cwd: repoRoot, env, stdio: "pipe" },
    );

    const port = await getFreePort();
    const apiUrl = `http://127.0.0.1:${port}`;
    const backendProc = spawn(
      uvicornBin,
      ["queuemind.api.main:app", "--host", "127.0.0.1", "--port", String(port)],
      { cwd: repoRoot, env, stdio: "pipe" },
    );

    await waitForHealth(apiUrl);

    const tokenRes = await fetch(`${apiUrl}/auth/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: "eve-eval-agent",
        password: evalServicePassword,
      }),
    });
    if (!tokenRes.ok) {
      throw new Error(`Failed to authenticate eval service account: ${tokenRes.status}`);
    }
    const tokenJson = (await tokenRes.json()) as { access_token: string };
    const authToken = tokenJson.access_token;

    // Run deterministic assessment across all 7 seeded cases via the real API
    for (let i = 1; i <= 7; i += 1) {
      const res = await fetch(`${apiUrl}/cases/CASE-000${i}/assess`, {
        method: "POST",
        headers: { Authorization: `Bearer ${authToken}` },
      });
      if (!res.ok) {
        throw new Error(`Failed to assess CASE-000${i} during eval setup: ${res.status}`);
      }
    }

    process.env.QUEUEMIND_EVAL_API_URL = apiUrl;
    process.env.QUEUEMIND_EVAL_BACKEND_TOKEN = authToken;
    if (
      process.env.QUEUEMIND_EVAL_LIVE !== "1" &&
      (process.env.QUEUEMIND_USE_MOCK_MODEL === "1" ||
        (!process.env.AI_GATEWAY_API_KEY &&
          !process.env.OPENAI_API_KEY &&
          !process.env.ANTHROPIC_API_KEY))
    ) {
      process.env.QUEUEMIND_EVAL_USE_MOCK_MODEL = "1";
    }

    return { backendProc, dbPath, apiUrl };
  },
  async teardown(context) {
    delete process.env.QUEUEMIND_EVAL_API_URL;
    delete process.env.QUEUEMIND_EVAL_BACKEND_TOKEN;
    delete process.env.QUEUEMIND_EVAL_USE_MOCK_MODEL;
    if (context?.backendProc && !context.backendProc.killed) {
      context.backendProc.kill("SIGTERM");
    }
    if (context?.dbPath && fs.existsSync(context.dbPath)) {
      fs.unlinkSync(context.dbPath);
    }
  },
});
