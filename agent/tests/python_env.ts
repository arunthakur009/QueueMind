import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export interface PythonRuntime {
  repoRoot: string;
  pythonBin: string;
}

export interface ResolvePythonOptions {
  env?: NodeJS.ProcessEnv;
  platform?: NodeJS.Platform;
  repoRoot?: string;
}

function findRepoRootUpward(startDir: string): string | null {
  let current = path.resolve(startDir);
  for (;;) {
    if (
      fs.existsSync(path.join(current, "pyproject.toml")) &&
      fs.existsSync(path.join(current, "scripts", "init_db.py"))
    ) {
      return current;
    }
    const parent = path.dirname(current);
    if (parent === current) {
      return null;
    }
    current = parent;
  }
}

/**
 * Resolve the repository root independent of process.cwd() and Eve bundler cache paths.
 */
export function resolveRepoRoot(fromUrl: string = import.meta.url): string {
  const thisDir = path.dirname(fileURLToPath(fromUrl));
  const fromModule = findRepoRootUpward(thisDir);
  if (fromModule) {
    return fromModule;
  }
  const fromCwd = findRepoRootUpward(process.cwd());
  if (fromCwd) {
    return fromCwd;
  }
  throw new Error(
    `Could not locate QueueMind repository root containing pyproject.toml from ${thisDir} or ${process.cwd()}.`,
  );
}

function isRunnablePython(candidate: string): boolean {
  try {
    execFileSync(candidate, ["--version"], { stdio: "pipe" });
    return true;
  } catch {
    return false;
  }
}

function getVenvPythonPath(repoRoot: string, platform: NodeJS.Platform): string {
  return platform === "win32"
    ? path.join(repoRoot, ".venv", "Scripts", "python.exe")
    : path.join(repoRoot, ".venv", "bin", "python");
}

function getPlatformFallbackCandidates(platform: NodeJS.Platform): string[] {
  return platform === "win32" ? ["python", "python3", "py"] : ["python3", "python"];
}

/**
 * Resolve the Python executable for backend database scripts and uvicorn:
 * 1. Explicit QUEUEMIND_PYTHON env var
 * 2. Repository .venv Python (.venv/bin/python or .venv/Scripts/python.exe)
 * 3. Platform PATH fallbacks (python3 / python)
 */
export function resolvePythonRuntime(options: ResolvePythonOptions = {}): PythonRuntime {
  const env = options.env ?? process.env;
  const platform = options.platform ?? process.platform;
  const repoRoot = options.repoRoot ?? resolveRepoRoot();

  const explicit = env.QUEUEMIND_PYTHON?.trim();
  if (explicit) {
    if ((explicit.includes("/") || explicit.includes("\\")) && !fs.existsSync(explicit)) {
      throw new Error(
        `QUEUEMIND_PYTHON="${explicit}" does not exist. Set QUEUEMIND_PYTHON to a valid Python executable.`,
      );
    }
    if (!isRunnablePython(explicit)) {
      throw new Error(
        `QUEUEMIND_PYTHON="${explicit}" is not a runnable Python executable.`,
      );
    }
    return { repoRoot, pythonBin: explicit };
  }

  const venvPython = getVenvPythonPath(repoRoot, platform);
  if (fs.existsSync(venvPython) && isRunnablePython(venvPython)) {
    return { repoRoot, pythonBin: venvPython };
  }

  const fallbacks = getPlatformFallbackCandidates(platform);
  for (const candidate of fallbacks) {
    if (isRunnablePython(candidate)) {
      return { repoRoot, pythonBin: candidate };
    }
  }

  throw new Error(
    `Could not locate a runnable Python interpreter. Checked QUEUEMIND_PYTHON (unset), ${venvPython}, and PATH fallbacks (${fallbacks.join(", ")}).`,
  );
}
