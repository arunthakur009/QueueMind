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

  it("submits login credentials without persisting any token in browser storage", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          authenticated: true,
          user: {
            id: "11111111-1111-4111-8111-111111111111",
            tenant_id: "22222222-2222-4222-8222-222222222222",
            username: "ops_lead",
            display_name: "Ops Lead",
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
      target: { value: "ops_lead" },
    });
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "Password123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Sign in to QueueMind/i }));

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/");
    });
    expect(fetchSpy).toHaveBeenCalledWith(
      "/api/auth/login",
      expect.objectContaining({ method: "POST" }),
    );
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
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
});
