export function createFakeJwt(payload: Record<string, unknown>): string {
  const encode = (obj: unknown) =>
    Buffer.from(JSON.stringify(obj), "utf8")
      .toString("base64")
      .replace(/=+$/g, "")
      .replace(/\+/g, "-")
      .replace(/\//g, "_");
  const header = encode({ alg: "HS256", typ: "JWT" });
  const body = encode(payload);
  return `${header}.${body}.test-signature`;
}

export function extractSetCookieHeaders(headers: Headers): string[] {
  const typed = headers as Headers & { getSetCookie?: () => string[] };
  if (typeof typed.getSetCookie === "function") {
    return typed.getSetCookie();
  }
  const combined = headers.get("set-cookie");
  return combined ? [combined] : [];
}

export function parseCookieAttributes(setCookieHeader: string): {
  name: string;
  value: string;
  attributes: Map<string, string | true>;
} {
  const parts = setCookieHeader.split(";").map((p) => p.trim());
  const [nameValue, ...rest] = parts;
  const eqIdx = nameValue.indexOf("=");
  const name = nameValue.slice(0, eqIdx);
  const value = nameValue.slice(eqIdx + 1);
  const attributes = new Map<string, string | true>();
  for (const attr of rest) {
    const idx = attr.indexOf("=");
    if (idx === -1) {
      attributes.set(attr.toLowerCase(), true);
    } else {
      attributes.set(attr.slice(0, idx).trim().toLowerCase(), attr.slice(idx + 1).trim());
    }
  }
  return { name, value, attributes };
}
