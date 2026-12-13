import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import { resolvePythonRuntime, resolveRepoRoot } from "./python_env.ts";

test("resolveRepoRoot finds repository root independent of process.cwd()", () => {
  const origCwd = process.cwd();
  try {
    process.chdir(os.tmpdir());
    const root = resolveRepoRoot();
    assert.equal(fs.existsSync(path.join(root, "pyproject.toml")), true);
    assert.equal(fs.existsSync(path.join(root, "scripts", "init_db.py")), true);
  } finally {
    process.chdir(origCwd);
  }
});

test("resolvePythonRuntime honors explicit QUEUEMIND_PYTHON and rejects invalid paths", () => {
  const runtime = resolvePythonRuntime({ env: {} });
  const fromExplicit = resolvePythonRuntime({
    env: { QUEUEMIND_PYTHON: runtime.pythonBin },
  });
  assert.equal(fromExplicit.pythonBin, runtime.pythonBin);

  assert.throws(
    () =>
      resolvePythonRuntime({
        env: { QUEUEMIND_PYTHON: "/nonexistent/path/to/python" },
      }),
    /QUEUEMIND_PYTHON=.*does not exist/,
  );
});

test("resolvePythonRuntime falls back to PATH when .venv is absent and fails clearly when missing", () => {
  const fakeRoot = fs.mkdtempSync(path.join(os.tmpdir(), "qm-no-venv-"));
  try {
    const resolved = resolvePythonRuntime({
      env: {},
      repoRoot: fakeRoot,
      platform: "linux",
    });
    assert.ok(resolved.pythonBin === "python3" || resolved.pythonBin === "python");

    assert.throws(
      () =>
        resolvePythonRuntime({
          env: { QUEUEMIND_PYTHON: "nonexistent-python-cmd-xyz" },
          repoRoot: fakeRoot,
        }),
      /QUEUEMIND_PYTHON=.*not a runnable Python executable/,
    );
  } finally {
    fs.rmSync(fakeRoot, { recursive: true, force: true });
  }
});
