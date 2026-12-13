const DEFAULT_API_URL = "http://127.0.0.1:8000";
const DEFAULT_EVE_URL = "http://127.0.0.1:4274";
const DEFAULT_BACKEND_TIMEOUT_MS = 10_000;
const DEFAULT_EVE_TIMEOUT_MS = 30_000;

function normalizeHttpUrl(raw: string, label: string): string {
  let parsed: URL;
  try {
    parsed = new URL(raw.trim());
  } catch {
    throw new Error(`${label} must be a valid http(s) URL`);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error(`${label} must use http or https protocol`);
  }
  return parsed.toString().replace(/\/+$/, "");
}

function parseBoundedMs(raw: string | undefined, fallback: number, min: number, max: number): number {
  if (!raw || !raw.trim()) {
    return fallback;
  }
  const num = Number(raw);
  if (!Number.isFinite(num)) {
    return fallback;
  }
  return Math.min(max, Math.max(min, Math.trunc(num)));
}

export function getApiBaseUrl(): string {
  return normalizeHttpUrl(
    process.env.QUEUEMIND_API_URL ?? DEFAULT_API_URL,
    "QUEUEMIND_API_URL",
  );
}

export function getEveBaseUrl(): string {
  return normalizeHttpUrl(
    process.env.QUEUEMIND_EVE_URL ?? DEFAULT_EVE_URL,
    "QUEUEMIND_EVE_URL",
  );
}

export function getBackendTimeoutMs(): number {
  return parseBoundedMs(
    process.env.QUEUEMIND_BACKEND_TIMEOUT_MS,
    DEFAULT_BACKEND_TIMEOUT_MS,
    500,
    120_000,
  );
}

export function getEveTimeoutMs(): number {
  return parseBoundedMs(
    process.env.QUEUEMIND_EVE_TIMEOUT_MS,
    DEFAULT_EVE_TIMEOUT_MS,
    500,
    300_000,
  );
}

export function isCookieSecure(): boolean {
  const override = process.env.QUEUEMIND_COOKIE_SECURE?.trim().toLowerCase();
  if (override === "true" || override === "1") {
    return true;
  }
  if (override === "false" || override === "0") {
    return false;
  }
  return process.env.NODE_ENV === "production";
}

export function getConfiguredWebOrigins(): string[] {
  const raw = process.env.QUEUEMIND_WEB_ORIGIN?.trim();
  if (!raw) {
    return [];
  }
  const parts = raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  const origins: string[] = [];
  for (const part of parts) {
    try {
      const parsed = new URL(part);
      if (parsed.protocol === "http:" || parsed.protocol === "https:") {
        origins.push(parsed.origin);
      }
    } catch {
      // Ignore malformed entry instead of widening origin trust
    }
  }
  return origins;
}
