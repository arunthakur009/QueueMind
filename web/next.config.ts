import os from "node:os";
import type { NextConfig } from "next";

function collectAllowedDevOrigins(): string[] | undefined {
  if (process.env.NODE_ENV === "production") {
    return undefined;
  }

  const hosts = new Set<string>(["localhost", "*.localhost", "127.0.0.1"]);

  const webOriginRaw = process.env.QUEUEMIND_WEB_ORIGIN?.trim();
  if (webOriginRaw) {
    for (const entry of webOriginRaw.split(",")) {
      const trimmed = entry.trim();
      if (!trimmed) continue;
      try {
        hosts.add(new URL(trimmed).hostname.toLowerCase());
      } catch {
        // ignore malformed origin entries
      }
    }
  }

  const extraDevOrigins = process.env.QUEUEMIND_ALLOWED_DEV_ORIGINS?.trim();
  if (extraDevOrigins) {
    for (const host of extraDevOrigins.split(",")) {
      const cleaned = host.trim().toLowerCase();
      if (cleaned && cleaned !== "*") {
        hosts.add(cleaned);
      }
    }
  }

  const interfaces = os.networkInterfaces();
  for (const entries of Object.values(interfaces)) {
    if (!entries) continue;
    for (const addr of entries) {
      if (addr.family === "IPv4" && !addr.internal && addr.address) {
        hosts.add(addr.address);
      }
    }
  }

  return Array.from(hosts);
}

const allowedDevOrigins = collectAllowedDevOrigins();

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  ...(allowedDevOrigins ? { allowedDevOrigins } : {}),
  turbopack: {
    root: import.meta.dirname,
  },
};

export default nextConfig;
