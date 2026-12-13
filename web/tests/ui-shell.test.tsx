import { act } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/components/AppShell";
import { LoginForm } from "@/components/LoginForm";

const pushMock = vi.fn();
const replaceMock = vi.fn();
const refreshMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: pushMock,
    replace: replaceMock,
    refresh: refreshMock,
  }),
  usePathname: () => "/",
}));

describe("Stage 3 Authenticated Shell & Login UI", () => {
  beforeEach(() => {
    pushMock.mockReset();
    replaceMock.mockReset();
    refreshMock.mockReset();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("submits POST JSON credentials to /api/auth/login (never GET/URL params), prevents duplicate submits, and handles empty tenant_slug", async () => {
    const consoleLogSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const consoleWarnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});

    let resolveFetch!: (value: Response) => void;
    const pendingFetch = new Promise<Response>((resolve) => {
      resolveFetch = resolve;
    });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockReturnValueOnce(pendingFetch);

    render(<LoginForm />);

    const form = screen.getByRole("form", { name: /Operator login form/i });
    expect(form.getAttribute("method")?.toLowerCase()).toBe("post");

    fireEvent.change(screen.getByLabelText(/Operator username/i), {
      target: { value: "  demo-admin  " },
    });
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "QueueMindDemo2026!" },
    });
    fireEvent.change(screen.getByLabelText(/Tenant identifier/i), {
      target: { value: "   " },
    });

    const submitBtn = screen.getByRole("button", { name: /Sign in to QueueMind/i });
    fireEvent.click(submitBtn);
    // Duplicate submission attempt before first finishes must be ignored
    fireEvent.submit(form);

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [requestUrl, requestInit] = fetchSpy.mock.calls[0]!;
    expect(requestUrl).toBe("/api/auth/login");
    expect(String(requestUrl)).not.toContain("username=");
    expect(String(requestUrl)).not.toContain("QueueMindDemo2026!");
    expect(String(requestUrl)).not.toContain("tenant_slug");
    expect(requestInit?.method).toBe("POST");
    expect(JSON.parse(String(requestInit?.body))).toEqual({
      username: "demo-admin",
      password: "QueueMindDemo2026!",
    });

    resolveFetch(
      new Response(
        JSON.stringify({
          authenticated: true,
          user: {
            id: "11111111-1111-4111-8111-111111111111",
            tenant_id: "00000000-0000-4000-8000-000000000001",
            username: "demo-admin",
            display_name: "Demo Operations Admin",
            role: "admin",
            is_active: true,
            created_at: "2026-12-12T00:00:00Z",
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/");
      expect(refreshMock).toHaveBeenCalled();
    });
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    for (const spy of [consoleLogSpy, consoleErrorSpy, consoleWarnSpy]) {
      for (const call of spy.mock.calls) {
        expect(JSON.stringify(call)).not.toContain("QueueMindDemo2026!");
      }
      spy.mockRestore();
    }
  });

  it("includes trimmed tenant_slug when supplied and surfaces 401/403/network errors cleanly", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Invalid username or password." }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Origin is not permitted" }), {
          status: 403,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            authenticated: true,
            user: {
              id: "11111111-1111-4111-8111-111111111111",
              tenant_id: "00000000-0000-4000-8000-000000000001",
              username: "demo-ops",
              display_name: "Demo Ops",
              role: "ops_lead",
              is_active: true,
              created_at: "2026-12-12T00:00:00Z",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );

    render(<LoginForm />);
    fireEvent.change(screen.getByLabelText(/Operator username/i), {
      target: { value: "demo-ops" },
    });
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "WrongPass!" },
    });
    fireEvent.change(screen.getByLabelText(/Tenant identifier/i), {
      target: { value: "  tenant-acme  " },
    });

    // 1. 401 invalid credentials -> button re-enabled
    fireEvent.click(screen.getByRole("button", { name: /Sign in to QueueMind/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Invalid username or password.");
      expect(screen.getByRole("button", { name: /Sign in to QueueMind/i })).toBeEnabled();
    });
    expect(JSON.parse(String(fetchSpy.mock.calls[0]?.[1]?.body))).toEqual({
      username: "demo-ops",
      password: "WrongPass!",
      tenant_slug: "tenant-acme",
    });

    // 2. 403 error -> button re-enabled
    fireEvent.click(screen.getByRole("button", { name: /Sign in to QueueMind/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Origin is not permitted");
      expect(screen.getByRole("button", { name: /Sign in to QueueMind/i })).toBeEnabled();
    });

    // 3. Network failure -> button re-enabled
    fireEvent.click(screen.getByRole("button", { name: /Sign in to QueueMind/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/Unable to reach the authentication service/i);
      expect(screen.getByRole("button", { name: /Sign in to QueueMind/i })).toBeEnabled();
    });
    expect(replaceMock).not.toHaveBeenCalled();

    // 4. Recoverable retry succeeds once credentials/network recover
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "QueueMindDemo2026!" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Sign in to QueueMind/i }));
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledTimes(4);
      expect(replaceMock).toHaveBeenCalledWith("/");
    });
  });

  it("renders operator identity, tenant, role-scoped nav, health check, and logout", async () => {
    document.cookie = "qm_csrf=test-csrf-value; path=/";
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            status: "ok",
            service: "queuemind-api",
            database_connected: true,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );

    render(
      <AppShell
        principal={{
          user_id: "11111111-1111-4111-8111-111111111111",
          tenant_id: "22222222-2222-4222-8222-222222222222",
          tenant_slug: "acme",
          username: "agent_sara",
          display_name: "Sara Support",
          role: "support_agent",
        }}
      >
        <div>Shell Content</div>
      </AppShell>,
    );

    expect(screen.getByTestId("operator-display-name")).toHaveTextContent("Sara Support");
    expect(screen.getByTestId("operator-role")).toHaveTextContent("Support Agent");
    expect(screen.getByText("acme")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Queue" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Approvals" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Assistant" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Audit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin" })).not.toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByTestId("backend-health-indicator")).toHaveTextContent("Backend Healthy");
    });

    fireEvent.click(screen.getByRole("button", { name: "Logout" }));

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/login");
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    const logoutCallInit = fetchSpy.mock.calls[1]?.[1];
    const logoutHeaders = new Headers(logoutCallInit?.headers);
    expect(logoutHeaders.get("X-CSRF-Token")).toBe("test-csrf-value");
  });

  it("SSR login markup enforces POST method and disables submit until hydration completes", () => {
    const ssrHtml = renderToString(<LoginForm />);
    expect(ssrHtml).toMatch(/method="post"/i);
    expect(ssrHtml).toMatch(/<button[^>]*type="submit"[^>]*disabled=""/i);
  });

  it("enables Sign In button after real React hydrateRoot and submits POST /api/auth/login", async () => {
    const ssrHtml = renderToString(<LoginForm />);
    const container = document.createElement("div");
    container.innerHTML = ssrHtml;
    document.body.appendChild(container);

    try {
      const preHydrationButton = container.querySelector(
        'button[type="submit"]',
      ) as HTMLButtonElement | null;
      expect(preHydrationButton).not.toBeNull();
      expect(preHydrationButton?.disabled).toBe(true);

      let root: ReturnType<typeof hydrateRoot> | null = null;
      await act(async () => {
        root = hydrateRoot(container, <LoginForm />);
      });

      const postHydrationButton = container.querySelector(
        'button[type="submit"]',
      ) as HTMLButtonElement | null;
      expect(postHydrationButton).not.toBeNull();
      expect(postHydrationButton?.disabled).toBe(false);

      const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            authenticated: true,
            user: {
              id: "11111111-1111-4111-8111-111111111111",
              tenant_id: "00000000-0000-4000-8000-000000000001",
              username: "demo-admin",
              display_name: "Demo Admin",
              role: "admin",
              is_active: true,
              created_at: "2026-12-12T00:00:00Z",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );

      fireEvent.change(container.querySelector('#username')!, {
        target: { value: "demo-admin" },
      });
      fireEvent.change(container.querySelector('#password')!, {
        target: { value: "QueueMindDemo2026!" },
      });
      await act(async () => {
        postHydrationButton?.click();
      });

      await waitFor(() => {
        expect(fetchSpy).toHaveBeenCalledWith(
          "/api/auth/login",
          expect.objectContaining({ method: "POST" }),
        );
        expect(replaceMock).toHaveBeenCalledWith("/");
      });

      await act(async () => {
        root?.unmount();
      });
    } finally {
      container.remove();
    }
  });
});
