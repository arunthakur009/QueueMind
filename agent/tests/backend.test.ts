import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { z } from "zod";

import {
  BackendHttpError,
  BackendResponseError,
  BackendUnavailableError,
  callBackend,
  resetBackendAuthCache,
} from "../agent/lib/backend.ts";

const SampleSchema = z.object({ ok: z.boolean() });

const ORIGINAL_ENV = { ...process.env };

afterEach(() => {
  process.env = { ...ORIGINAL_ENV };
  resetBackendAuthCache();
});

test("GET retries transient 503 up to maxRetries then succeeds", async () => {
  process.env.QUEUEMIND_EVAL_BACKEND_TOKEN = "test-jwt-token";
  let calls = 0;

  const result = await callBackend("/health", SampleSchema, {
    fetchImpl: async (_url, init) => {
      calls += 1;
      const headers = new Headers(init?.headers);
      assert.equal(headers.get("Authorization"), "Bearer test-jwt-token");
      assert.ok(headers.get("X-Correlation-ID"));
      if (calls < 3) {
        return new Response("temporarily busy", { status: 503 });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    },
    sleepImpl: async () => {},
  });

  assert.equal(calls, 3);
  assert.deepEqual(result, { ok: true });
});

test("POST without retryable does not retry transient 503 and preserves Idempotency-Key", async () => {
  process.env.QUEUEMIND_EVAL_BACKEND_TOKEN = "test-jwt-token";
  let calls = 0;

  await assert.rejects(
    () =>
      callBackend("/cases/CASE-0001/approvals", SampleSchema, {
        method: "POST",
        idempotencyKey: "idem-key-123",
        body: { action_type: "ORDER_CANCELLATION", proposed_action: {} },
        fetchImpl: async (_url, init) => {
          calls += 1;
          const headers = new Headers(init?.headers);
          assert.equal(headers.get("Idempotency-Key"), "idem-key-123");
          return new Response("upstream error", { status: 503 });
        },
        sleepImpl: async () => {},
      }),
    BackendHttpError,
  );

  assert.equal(calls, 1);
});

test("403 forbidden is never retried even for GET", async () => {
  let calls = 0;
  await assert.rejects(
    () =>
      callBackend("/audit/verify", SampleSchema, {
        fetchImpl: async () => {
          calls += 1;
          return new Response(JSON.stringify({ detail: "Forbidden" }), { status: 403 });
        },
        sleepImpl: async () => {},
      }),
    (err: unknown) => err instanceof BackendHttpError && err.status === 403,
  );
  assert.equal(calls, 1);
});

test("network failure after retries throws BackendUnavailableError", async () => {
  let calls = 0;
  await assert.rejects(
    () =>
      callBackend("/queue", SampleSchema, {
        fetchImpl: async () => {
          calls += 1;
          throw new Error("ECONNREFUSED");
        },
        sleepImpl: async () => {},
      }),
    BackendUnavailableError,
  );
  assert.equal(calls, 3);
});

test("malformed JSON throws BackendResponseError without retrying", async () => {
  let calls = 0;
  await assert.rejects(
    () =>
      callBackend("/cases", SampleSchema, {
        fetchImpl: async () => {
          calls += 1;
          return new Response("<html>502 Bad Gateway</html>", { status: 200 });
        },
        sleepImpl: async () => {},
      }),
    BackendResponseError,
  );
  assert.equal(calls, 1);
});

test("exchanges username and password for cached bearer token", async () => {
  delete process.env.QUEUEMIND_EVAL_BACKEND_TOKEN;
  delete process.env.QUEUEMIND_BACKEND_TOKEN;
  process.env.QUEUEMIND_BACKEND_USERNAME = "eve-service";
  process.env.QUEUEMIND_BACKEND_PASSWORD = "service-password-123";

  let authCalls = 0;
  let apiCalls = 0;
  const mockFetch: typeof fetch = async (url, init) => {
    const urlStr = String(url);
    if (urlStr.endsWith("/auth/token")) {
      authCalls += 1;
      return new Response(JSON.stringify({ access_token: "minted-jwt", expires_in: 3600 }), {
        status: 200,
      });
    }
    apiCalls += 1;
    const headers = new Headers(init?.headers);
    assert.equal(headers.get("Authorization"), "Bearer minted-jwt");
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  };

  await callBackend("/health", SampleSchema, { fetchImpl: mockFetch, sleepImpl: async () => {} });
  await callBackend("/health", SampleSchema, { fetchImpl: mockFetch, sleepImpl: async () => {} });
  assert.equal(authCalls, 1);
  assert.equal(apiCalls, 2);
});
