const UUID_SEGMENT = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const CASE_ID_OR_REF_SEGMENT = `(?:${UUID_SEGMENT}|[A-Za-z0-9][A-Za-z0-9_-]{0,63})`;
const SAFE_EVE_ID_SEGMENT = "[A-Za-z0-9_.:-]{1,128}";

interface RouteRule {
  methods: ReadonlySet<string>;
  pattern: RegExp;
  streaming?: boolean;
}

const BACKEND_RULES: readonly RouteRule[] = [
  { methods: new Set(["GET"]), pattern: /^health$/ },
  { methods: new Set(["GET"]), pattern: /^ready$/ },
  { methods: new Set(["GET"]), pattern: /^auth\/me$/ },
  { methods: new Set(["GET"]), pattern: /^queue$/ },
  { methods: new Set(["GET"]), pattern: /^cases$/ },
  { methods: new Set(["GET"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}$`, "i") },
  { methods: new Set(["GET"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/messages$`, "i") },
  { methods: new Set(["GET"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/assessments$`, "i") },
  { methods: new Set(["GET", "POST"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/approvals$`, "i") },
  { methods: new Set(["GET"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/executions$`, "i") },
  { methods: new Set(["GET"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/audit$`, "i") },
  {
    methods: new Set(["GET"]),
    pattern: new RegExp(
      `^cases/${CASE_ID_OR_REF_SEGMENT}/verification/(order|refund|installation|service-history)$`,
      "i",
    ),
  },
  { methods: new Set(["GET", "POST"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/drafts$`, "i") },
  { methods: new Set(["POST"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/drafts/validate$`, "i") },
  { methods: new Set(["GET"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/drafts/${UUID_SEGMENT}$`, "i") },
  {
    methods: new Set(["POST"]),
    pattern: new RegExp(
      `^cases/${CASE_ID_OR_REF_SEGMENT}/drafts/${UUID_SEGMENT}/(edit|submit-approval|decision|deliver)$`,
      "i",
    ),
  },
  { methods: new Set(["POST"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/assess$`, "i") },
  { methods: new Set(["POST"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/assign$`, "i") },
  { methods: new Set(["POST"]), pattern: new RegExp(`^cases/${CASE_ID_OR_REF_SEGMENT}/status$`, "i") },
  { methods: new Set(["GET"]), pattern: /^approvals$/ },
  { methods: new Set(["POST"]), pattern: new RegExp(`^approvals/${UUID_SEGMENT}/decision$`, "i") },
  { methods: new Set(["POST"]), pattern: new RegExp(`^approvals/${UUID_SEGMENT}/execute$`, "i") },
  { methods: new Set(["GET"]), pattern: /^analytics\/summary$/ },
  { methods: new Set(["GET"]), pattern: /^audit\/verify$/ },
  { methods: new Set(["GET"]), pattern: /^audit\/logs$/ },
  { methods: new Set(["GET", "POST"]), pattern: /^users$/ },
];

const EVE_RULES: readonly RouteRule[] = [
  { methods: new Set(["GET", "HEAD"]), pattern: /^v1\/health$/ },
  { methods: new Set(["GET"]), pattern: /^v1\/info$/ },
  { methods: new Set(["POST"]), pattern: /^v1\/session$/ },
  { methods: new Set(["POST"]), pattern: new RegExp(`^v1/session/${SAFE_EVE_ID_SEGMENT}$`) },
  {
    methods: new Set(["POST"]),
    pattern: new RegExp(`^v1/session/${SAFE_EVE_ID_SEGMENT}/(cancel|compact|clear|end|reset)$`),
  },
  {
    methods: new Set(["GET"]),
    pattern: new RegExp(`^v1/session/${SAFE_EVE_ID_SEGMENT}/stream$`),
    streaming: true,
  },
  {
    methods: new Set(["GET"]),
    pattern: new RegExp(`^v1/session/${SAFE_EVE_ID_SEGMENT}/descendants/stream$`),
    streaming: true,
  },
  {
    methods: new Set(["GET"]),
    pattern: new RegExp(
      `^v1/session/${SAFE_EVE_ID_SEGMENT}/subagents/${SAFE_EVE_ID_SEGMENT}/${SAFE_EVE_ID_SEGMENT}/stream$`,
    ),
    streaming: true,
  },
];

export type AllowlistMatch =
  | { allowed: true; upstreamPath: string; streaming: boolean }
  | { allowed: false; status: 400 | 403 | 405; detail: string };

export function sanitizeSegments(rawUrl: string, rawSegments: readonly string[]): string | null {
  const pathname = (() => {
    try {
      return new URL(rawUrl).pathname;
    } catch {
      return rawUrl;
    }
  })();

  if (/%2e/i.test(pathname) || /%2f/i.test(pathname) || /%5c/i.test(pathname) || pathname.includes("\\")) {
    return null;
  }

  if (rawSegments.length === 0) {
    return null;
  }

  for (const seg of rawSegments) {
    if (!seg || seg === "." || seg === ".." || seg.includes("/") || seg.includes("\\") || seg.includes("\0")) {
      return null;
    }
    if (/[\x00-\x1f\x7f]/.test(seg)) {
      return null;
    }
  }
  return rawSegments.join("/");
}

export function matchBackendProxyRoute(
  method: string,
  rawUrl: string,
  segments: readonly string[],
): AllowlistMatch {
  const normalized = sanitizeSegments(rawUrl, segments);
  if (!normalized) {
    return { allowed: false, status: 400, detail: "Invalid backend proxy path" };
  }

  const upperMethod = method.toUpperCase();
  const pathMatchedRules = BACKEND_RULES.filter((rule) => rule.pattern.test(normalized));
  if (pathMatchedRules.length === 0) {
    return { allowed: false, status: 403, detail: "Path not permitted through dashboard proxy" };
  }
  const methodMatched = pathMatchedRules.find((rule) => rule.methods.has(upperMethod));
  if (!methodMatched) {
    return { allowed: false, status: 405, detail: "Method not permitted for this backend route" };
  }
  return { allowed: true, upstreamPath: `/${normalized}`, streaming: false };
}

export function matchEveProxyRoute(
  method: string,
  rawUrl: string,
  segments: readonly string[],
): AllowlistMatch {
  const normalized = sanitizeSegments(rawUrl, segments);
  if (!normalized) {
    return { allowed: false, status: 400, detail: "Invalid Eve proxy path" };
  }

  const upperMethod = method.toUpperCase();
  const pathMatchedRules = EVE_RULES.filter((rule) => rule.pattern.test(normalized));
  if (pathMatchedRules.length === 0) {
    return { allowed: false, status: 403, detail: "Path not permitted through Eve proxy" };
  }
  const methodMatched = pathMatchedRules.find((rule) => rule.methods.has(upperMethod));
  if (!methodMatched) {
    return { allowed: false, status: 405, detail: "Method not permitted for this Eve route" };
  }
  return {
    allowed: true,
    upstreamPath: `/eve/${normalized}`,
    streaming: Boolean(methodMatched.streaming),
  };
}
