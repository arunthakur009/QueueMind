import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// Node 25/26 defines global localStorage/sessionStorage getters without a backing
// --localstorage-file, causing Vitest's jsdom populateGlobal to skip copying jsdom's
// Storage instances onto globalThis/window. Expose jsdom's real Storage objects here.
const jsdomWindow = (
  globalThis as {
    jsdom?: { window?: { localStorage?: Storage; sessionStorage?: Storage } };
  }
).jsdom?.window;

if (typeof window !== "undefined" && jsdomWindow) {
  for (const key of ["localStorage", "sessionStorage"] as const) {
    const storage = jsdomWindow[key];
    if (storage) {
      Object.defineProperty(window, key, {
        value: storage,
        configurable: true,
        enumerable: true,
        writable: true,
      });
    }
  }
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
