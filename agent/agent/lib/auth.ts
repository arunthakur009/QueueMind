import crypto from "node:crypto";
import {
  extractBearerToken,
  HttpError,
  localDev,
  UnauthenticatedError,
  withAuthChallenges,
  type AuthFn,
} from "eve/channels/auth";
import type { SessionAuthContext, SessionContext } from "eve/context";

export const QUEUEMIND_JWT_ISSUER = "queuemind-api";
export const QUEUEMIND_JWT_AUDIENCE = "queuemind";
export const ALLOWED_USER_ROLES = new Set([
  "support_agent",
  "support_manager",
  "ops_lead",
  "admin",
]);

const UUID_REGEX =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export class OperatorAuthError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "OperatorAuthError";
  }
}

export interface VerifiedJwtClaims {
  readonly userId: string;
  readonly tenantId: string;
  readonly username: string;
  readonly role: "support_agent" | "support_manager" | "ops_lead" | "admin";
  readonly issuedAtSeconds: number;
  readonly expiresAtSeconds: number;
  readonly jti: string;
}

interface StoredOperatorToken {
  readonly rawToken: string;
  readonly userId: string;
  readonly tenantId: string;
  readonly username: string;
  readonly role: string;
  readonly expiresAtMs: number;
}

const verifiedTokenVault = new Map<string, StoredOperatorToken>();

export function clearVerifiedTokenVault(): void {
  verifiedTokenVault.clear();
}

function pruneExpiredVaultEntries(nowMs: number): void {
  for (const [key, entry] of verifiedTokenVault.entries()) {
    if (entry.expiresAtMs <= nowMs) {
      verifiedTokenVault.delete(key);
    }
  }
}

function computeTokenRef(rawToken: string): string {
  return crypto.createHash("sha256").update(rawToken, "utf8").digest("hex");
}

function decodeBase64UrlJson(segment: string): Record<string, unknown> {
  if (!segment || !/^[A-Za-z0-9_-]+$/.test(segment)) {
    throw new OperatorAuthError("Malformed JWT encoding.");
  }
  const decoded = Buffer.from(segment, "base64url").toString("utf8");
  const parsed: unknown = JSON.parse(decoded);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new OperatorAuthError("Invalid JWT JSON object.");
  }
  return parsed as Record<string, unknown>;
}

export function isProductionRuntime(env: NodeJS.ProcessEnv = process.env): boolean {
  const nodeEnv = env.NODE_ENV?.trim().toLowerCase();
  const qmEnv = env.QUEUEMIND_ENV?.trim().toLowerCase();
  return nodeEnv === "production" || qmEnv === "production";
}

export function isExplicitLocalDevMode(env: NodeJS.ProcessEnv = process.env): boolean {
  if (isProductionRuntime(env)) {
    return false;
  }
  return env.EVE_DEV === "1" || env.QUEUEMIND_ALLOW_LOCAL_DEV_AUTH === "1";
}

export function resolveConfiguredAuthSecret(
  overrideSecret?: string,
  env: NodeJS.ProcessEnv = process.env,
): string {
  const secret = (overrideSecret ?? env.QUEUEMIND_AUTH_SECRET ?? "").trim();
  if (!secret) {
    throw new OperatorAuthError(
      "QUEUEMIND_AUTH_SECRET is not configured for Eve authentication.",
    );
  }
  if (isProductionRuntime(env) && secret.length < 32) {
    throw new OperatorAuthError(
      "QUEUEMIND_AUTH_SECRET must be at least 32 characters in production.",
    );
  }
  return secret;
}

export function verifyQueueMindJwt(
  rawToken: string,
  options: {
    secret?: string;
    nowSeconds?: number;
    env?: NodeJS.ProcessEnv;
  } = {},
): VerifiedJwtClaims {
  const trimmed = rawToken.trim();
  const parts = trimmed.split(".");
  if (parts.length !== 3) {
    throw new OperatorAuthError("Malformed bearer token.");
  }

  const [headerB64, payloadB64, signatureB64] = parts;
  let header: Record<string, unknown>;
  let payload: Record<string, unknown>;
  let providedSig: Buffer;
  try {
    header = decodeBase64UrlJson(headerB64);
    payload = decodeBase64UrlJson(payloadB64);
    if (!signatureB64 || !/^[A-Za-z0-9_-]+$/.test(signatureB64)) {
      throw new OperatorAuthError("Invalid bearer token signature encoding.");
    }
    providedSig = Buffer.from(signatureB64, "base64url");
  } catch (err) {
    if (err instanceof OperatorAuthError) throw err;
    throw new OperatorAuthError("Invalid bearer token encoding.");
  }

  if (header.alg !== "HS256" || header.typ !== "JWT") {
    throw new OperatorAuthError("Unsupported JWT algorithm or type.");
  }

  const secret = resolveConfiguredAuthSecret(options.secret, options.env);
  const expectedSig = crypto
    .createHmac("sha256", Buffer.from(secret, "utf8"))
    .update(`${headerB64}.${payloadB64}`, "ascii")
    .digest();

  if (
    providedSig.length !== expectedSig.length ||
    !crypto.timingSafeEqual(providedSig, expectedSig)
  ) {
    throw new OperatorAuthError("Invalid bearer token signature.");
  }

  const exp = payload.exp;
  const iat = payload.iat;
  if (
    typeof exp !== "number" ||
    !Number.isInteger(exp) ||
    typeof iat !== "number" ||
    !Number.isInteger(iat)
  ) {
    throw new OperatorAuthError("Bearer token is missing valid integer timestamps.");
  }

  const nowSeconds = options.nowSeconds ?? Math.floor(Date.now() / 1000);
  if (nowSeconds >= exp) {
    throw new OperatorAuthError("Bearer token has expired.");
  }

  // Strictly enforce issuer and audience (reject legacy tokens lacking iss/aud)
  if (payload.iss !== QUEUEMIND_JWT_ISSUER) {
    throw new OperatorAuthError("Invalid or missing token issuer.");
  }
  if (payload.aud !== QUEUEMIND_JWT_AUDIENCE) {
    throw new OperatorAuthError("Invalid or missing token audience.");
  }

  const sub = payload.sub;
  const tenantId = payload.tenant_id;
  const username = payload.username;
  const role = payload.role;
  const jti = typeof payload.jti === "string" ? payload.jti : "";

  if (typeof sub !== "string" || !UUID_REGEX.test(sub)) {
    throw new OperatorAuthError("Token has invalid subject identity claim.");
  }
  if (typeof tenantId !== "string" || !UUID_REGEX.test(tenantId)) {
    throw new OperatorAuthError("Token has invalid tenant_id claim.");
  }
  if (typeof username !== "string" || username.trim().length === 0) {
    throw new OperatorAuthError("Token has invalid username claim.");
  }
  if (typeof role !== "string" || !ALLOWED_USER_ROLES.has(role)) {
    throw new OperatorAuthError("Token has invalid role claim.");
  }

  return {
    userId: sub,
    tenantId,
    username: username.trim(),
    role: role as VerifiedJwtClaims["role"],
    issuedAtSeconds: iat,
    expiresAtSeconds: exp,
    jti,
  };
}

export function assertProductionAuthConfigured(
  overrideSecret?: string,
  env: NodeJS.ProcessEnv = process.env,
): void {
  if (isProductionRuntime(env)) {
    resolveConfiguredAuthSecret(overrideSecret, env);
  }
}

export function createQueueMindJwtAuth(
  options: {
    secret?: string;
    env?: NodeJS.ProcessEnv;
    nowMs?: () => number;
  } = {},
): AuthFn<Request> {
  return withAuthChallenges(
    async (request: Request): Promise<SessionAuthContext | null> => {
      const env = options.env ?? process.env;
      if (isProductionRuntime(env)) {
        try {
          resolveConfiguredAuthSecret(options.secret, env);
        } catch {
          throw new HttpError(503, {
            code: "auth_not_configured",
            message: "Authentication secret is not configured.",
          });
        }
      }

      const authHeader = request.headers.get("authorization");

      // Missing Authorization header skips to next policy in dev or yields 401 in production.
      if (!authHeader || authHeader.trim().length === 0) {
        return null;
      }

      // Any non-empty Authorization header must be a valid QueueMind Bearer JWT;
      // never fall through to localDev() on malformed or forged credentials.
      const rawToken = extractBearerToken(authHeader);
      if (!rawToken) {
        throw new UnauthenticatedError({
          code: "invalid_authorization_header",
          message: "Bearer JWT authentication is required.",
        });
      }

      const nowMs = options.nowMs ? options.nowMs() : Date.now();
      let claims: VerifiedJwtClaims;
      try {
        claims = verifyQueueMindJwt(rawToken, {
          secret: options.secret,
          nowSeconds: Math.floor(nowMs / 1000),
          env,
        });
      } catch (err) {
        const message =
          err instanceof OperatorAuthError
            ? err.message
            : "Bearer token validation failed.";
        throw new UnauthenticatedError({
          code: "invalid_bearer_token",
          message,
        });
      }

      pruneExpiredVaultEntries(nowMs);
      const tokenRef = computeTokenRef(rawToken);
      verifiedTokenVault.set(tokenRef, {
        rawToken,
        userId: claims.userId,
        tenantId: claims.tenantId,
        username: claims.username,
        role: claims.role,
        expiresAtMs: claims.expiresAtSeconds * 1000,
      });

      // Only non-secret identity metadata enters SessionAuthContext.attributes;
      // raw JWT stays strictly server-side inside verifiedTokenVault.
      return {
        authenticator: "queuemind-jwt",
        issuer: QUEUEMIND_JWT_ISSUER,
        principalId: claims.userId,
        principalType: "user",
        subject: claims.userId,
        attributes: {
          tenantId: claims.tenantId,
          username: claims.username,
          role: claims.role,
          jti: claims.jti,
          tokenRef,
        },
      };
    },
    [{ scheme: "Bearer" }],
  );
}

export function buildEveChannelAuth(
  options: {
    secret?: string;
    env?: NodeJS.ProcessEnv;
  } = {},
): AuthFn<Request>[] {
  const env = options.env ?? process.env;
  const policies: AuthFn<Request>[] = [
    createQueueMindJwtAuth({ secret: options.secret, env }),
  ];
  if (isExplicitLocalDevMode(env)) {
    policies.push(localDev());
  }
  return policies;
}

export function resolveOperatorTokenFromSession(
  session: SessionContext["session"] | undefined,
  options: { nowMs?: () => number; env?: NodeJS.ProcessEnv } = {},
): string | undefined {
  if (!session) {
    return undefined;
  }

  const current = session.auth.current;
  const env = options.env ?? process.env;
  const nowMs = options.nowMs ? options.nowMs() : Date.now();

  if (current === null) {
    throw new OperatorAuthError(
      "Unauthenticated session cannot access the QueueMind backend.",
    );
  }

  if (current.authenticator === "queuemind-jwt") {
    const tokenRef = current.attributes.tokenRef;
    const expectedTenantId = current.attributes.tenantId;
    const expectedRole = current.attributes.role;
    if (
      typeof tokenRef !== "string" ||
      typeof expectedTenantId !== "string" ||
      typeof expectedRole !== "string"
    ) {
      throw new OperatorAuthError(
        "Operator session context is missing verified identity attributes.",
      );
    }

    const stored = verifiedTokenVault.get(tokenRef);
    if (!stored || stored.expiresAtMs <= nowMs) {
      verifiedTokenVault.delete(tokenRef);
      throw new OperatorAuthError(
        "Verified operator bearer token is unavailable or expired; please re-authenticate.",
      );
    }

    if (
      stored.userId !== current.principalId ||
      stored.tenantId !== expectedTenantId ||
      stored.role !== expectedRole
    ) {
      throw new OperatorAuthError(
        "Operator session token binding mismatch; refusing backend call.",
      );
    }

    return stored.rawToken;
  }

  if (current.authenticator === "local-dev") {
    if (!isExplicitLocalDevMode(env)) {
      throw new OperatorAuthError(
        "Development authentication cannot authorize backend requests outside explicit local dev mode.",
      );
    }
    return undefined;
  }

  throw new OperatorAuthError(
    `Unsupported Eve session authenticator '${current.authenticator}'.`,
  );
}
