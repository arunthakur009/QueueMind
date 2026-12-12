import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_GATEWAY_MODEL,
  getConfiguredContextWindowTokens,
  getConfiguredModelId,
  getConfiguredProvider,
  resolveModelSelectionFromEnv,
} from "../agent/lib/model.ts";

test("mock precedence overrides openrouter and missing keys", async () => {
  const result = await resolveModelSelectionFromEnv({
    QUEUEMIND_USE_MOCK_MODEL: "1",
    QUEUEMIND_LLM_PROVIDER: "openrouter",
  });
  assert.equal(typeof result, "object");
  assert.ok(typeof result === "object" && result !== null && "model" in result);
  assert.equal(result.modelContextWindowTokens, 1_000_000);
  const modelObj = result.model as { provider: string; modelId: string };
  assert.equal(modelObj.provider, "queuemind-evals");
  assert.equal(modelObj.modelId, "queuemind-backend-driver");
});

test("gateway provider defaults explicitly to DEFAULT_GATEWAY_MODEL", async () => {
  assert.equal(getConfiguredProvider({}), "gateway");
  assert.equal(getConfiguredModelId("gateway", {}), DEFAULT_GATEWAY_MODEL);

  const selection = await resolveModelSelectionFromEnv({
    QUEUEMIND_LLM_PROVIDER: "gateway",
  });
  assert.equal(selection, DEFAULT_GATEWAY_MODEL);

  const customGateway = await resolveModelSelectionFromEnv({
    QUEUEMIND_LLM_PROVIDER: "gateway",
    QUEUEMIND_AGENT_MODEL: "anthropic/claude-sonnet-4.6",
    QUEUEMIND_MODEL_CONTEXT_WINDOW: "200000",
  });
  assert.deepEqual(customGateway, {
    model: "anthropic/claude-sonnet-4.6",
    modelContextWindowTokens: 200_000,
  });
});

test("invalid provider name is rejected", async () => {
  await assert.rejects(
    () => resolveModelSelectionFromEnv({ QUEUEMIND_LLM_PROVIDER: "bedrock-custom" }),
    /Invalid QUEUEMIND_LLM_PROVIDER "bedrock-custom"/,
  );
});

test("openrouter requires explicit QUEUEMIND_AGENT_MODEL without unverified default", async () => {
  await assert.rejects(
    () =>
      resolveModelSelectionFromEnv({
        QUEUEMIND_LLM_PROVIDER: "openrouter",
        OPENROUTER_API_KEY: "test-not-a-real-key-value",
        QUEUEMIND_MODEL_CONTEXT_WINDOW: "128000",
      }),
    /QUEUEMIND_AGENT_MODEL must be set/,
  );

  await assert.rejects(
    () =>
      resolveModelSelectionFromEnv({
        QUEUEMIND_LLM_PROVIDER: "openrouter",
        QUEUEMIND_AGENT_MODEL: "your_actual_openrouter_model_id",
        OPENROUTER_API_KEY: "test-not-a-real-key-value",
        QUEUEMIND_MODEL_CONTEXT_WINDOW: "128000",
      }),
    /QUEUEMIND_AGENT_MODEL must be set/,
  );
});

test("openrouter rejects missing or placeholder OPENROUTER_API_KEY without exposing secret", async () => {
  const sentinelSecret = "super-secret-value-never-leak";
  await assert.rejects(
    () =>
      resolveModelSelectionFromEnv({
        QUEUEMIND_LLM_PROVIDER: "openrouter",
        QUEUEMIND_AGENT_MODEL: "openai/gpt-4o-mini",
        QUEUEMIND_MODEL_CONTEXT_WINDOW: "128000",
      }),
    (err: unknown) => {
      assert.ok(err instanceof Error);
      assert.match(err.message, /OPENROUTER_API_KEY must be set/);
      assert.ok(!err.message.includes(sentinelSecret));
      return true;
    },
  );

  await assert.rejects(
    () =>
      resolveModelSelectionFromEnv({
        QUEUEMIND_LLM_PROVIDER: "openrouter",
        QUEUEMIND_AGENT_MODEL: "openai/gpt-4o-mini",
        OPENROUTER_API_KEY: "your_api_key_here",
        QUEUEMIND_MODEL_CONTEXT_WINDOW: "128000",
      }),
    /OPENROUTER_API_KEY must be set/,
  );
});

test("context window validation rejects missing, non-integer, zero, and negative values", () => {
  assert.throws(
    () => getConfiguredContextWindowTokens("openai/gpt-4o-mini", true, {}),
    /QUEUEMIND_MODEL_CONTEXT_WINDOW.*must be set/,
  );
  assert.throws(
    () =>
      getConfiguredContextWindowTokens("openai/gpt-4o-mini", true, {
        QUEUEMIND_MODEL_CONTEXT_WINDOW: "0",
      }),
    /positive integer/,
  );
  assert.throws(
    () =>
      getConfiguredContextWindowTokens("openai/gpt-4o-mini", true, {
        QUEUEMIND_MODEL_CONTEXT_WINDOW: "-500",
      }),
    /positive integer/,
  );
  assert.throws(
    () =>
      getConfiguredContextWindowTokens("openai/gpt-4o-mini", true, {
        QUEUEMIND_MODEL_CONTEXT_WINDOW: "128k",
      }),
    /positive integer/,
  );
  assert.throws(
    () =>
      getConfiguredContextWindowTokens("openai/gpt-4o-mini", true, {
        QUEUEMIND_MODEL_CONTEXT_WINDOWS: "not-json",
      }),
    /valid JSON/,
  );

  assert.equal(
    getConfiguredContextWindowTokens("openai/gpt-4o-mini", true, {
      QUEUEMIND_MODEL_CONTEXT_WINDOWS: JSON.stringify({
        "openai/gpt-4o-mini": 128000,
        "google/gemini-2.5-pro": 1048576,
      }),
    }),
    128_000,
  );
});

test("invalid QUEUEMIND_USE_MOCK_MODEL value is rejected without exposing value", async () => {
  const sentinel = "sk-or-secret-never-leak";
  await assert.rejects(
    () => resolveModelSelectionFromEnv({ QUEUEMIND_USE_MOCK_MODEL: sentinel }),
    (err: unknown) => {
      assert.ok(err instanceof Error);
      assert.match(err.message, /Invalid QUEUEMIND_USE_MOCK_MODEL value/);
      assert.ok(!err.message.includes(sentinel));
      return true;
    },
  );
});

test("openrouter returns direct LanguageModelV4 instance and configured context window", async () => {
  const sentinelSecret = "test-openrouter-secret-sentinel";
  const selection = await resolveModelSelectionFromEnv({
    QUEUEMIND_LLM_PROVIDER: "openrouter",
    QUEUEMIND_AGENT_MODEL: "openai/gpt-4o-mini",
    OPENROUTER_API_KEY: sentinelSecret,
    QUEUEMIND_MODEL_CONTEXT_WINDOW: "128000",
  });

  assert.equal(typeof selection, "object");
  assert.ok(typeof selection === "object" && selection !== null && "model" in selection);
  assert.equal(selection.modelContextWindowTokens, 128_000);
  const modelObj = selection.model as {
    specificationVersion: string;
    provider: string;
    modelId: string;
  };
  assert.equal(modelObj.specificationVersion, "v4");
  assert.equal(modelObj.provider, "openrouter");
  assert.equal(modelObj.modelId, "openai/gpt-4o-mini");
  assert.ok(!JSON.stringify(selection).includes(sentinelSecret));
});
