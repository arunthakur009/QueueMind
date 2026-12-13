import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AdminOperatorManager } from "@/components/admin/AdminOperatorManager";
import type { OperatorPrincipal, UserRead } from "@/lib/types";

const ADMIN_PRINCIPAL: OperatorPrincipal = {
  user_id: "11111111-1111-4111-8111-111111111111",
  tenant_id: "tttttttt-tttt-4ttt-8ttt-tttttttttttt",
  tenant_slug: "default",
  username: "admin_1",
  display_name: "Primary Admin",
  role: "admin",
};

const OPS_PRINCIPAL: OperatorPrincipal = {
  ...ADMIN_PRINCIPAL,
  username: "ops_lead",
  role: "ops_lead",
};

const INITIAL_USERS: UserRead[] = [
  {
    id: ADMIN_PRINCIPAL.user_id,
    tenant_id: ADMIN_PRINCIPAL.tenant_id,
    username: "admin_1",
    display_name: "Primary Admin",
    role: "admin",
    is_active: true,
    created_at: "2026-12-13T08:00:00Z",
  },
  {
    id: "22222222-2222-4222-8222-222222222222",
    tenant_id: ADMIN_PRINCIPAL.tenant_id,
    username: "agent_sara",
    display_name: "Sara Support",
    role: "support_agent",
    is_active: true,
    created_at: "2026-12-13T08:05:00Z",
  },
];

describe("Stage 5 Deliverable C — Admin Operator Management", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    document.cookie = "qm_csrf=admin-csrf-token; path=/";
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("renders operator directory without passwords or hashes and supports server filters", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/backend/users")) {
        return new Response(JSON.stringify(INITIAL_USERS), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(<AdminOperatorManager principalOverride={ADMIN_PRINCIPAL} />);

    await waitFor(() => expect(screen.getByTestId("user-row-admin_1")).toBeInTheDocument());
    expect(screen.getByTestId("user-row-agent_sara")).toHaveTextContent("Sara Support");
    expect(screen.getByTestId("user-row-agent_sara")).toHaveTextContent("Support Agent");
    expect(screen.getByTestId("admin-users-table").textContent).not.toMatch(/password|hash/i);

    fireEvent.change(screen.getByLabelText(/Role \(server filter\)/i), {
      target: { value: "support_agent" },
    });
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/api/backend/users?role=support_agent"),
        expect.any(Object),
      ),
    );
  });

  it("validates fields, provisions operator via CSRF-checked POST /users, clears password, and handles 409 duplicate username", async () => {
    let usersList = [...INITIAL_USERS];
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/backend/users") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify(usersList), { status: 200 });
      }
      if (url === "/api/backend/users" && init?.method === "POST") {
        const headers = new Headers(init.headers);
        expect(headers.get("X-CSRF-Token")).toBe("admin-csrf-token");
        const body = JSON.parse(String(init.body)) as {
          username: string;
          display_name: string;
          password: string;
          role: string;
        };
        if (body.username === "agent_sara") {
          return new Response(
            JSON.stringify({ detail: "Username 'agent_sara' already exists." }),
            { status: 409 },
          );
        }
        const created: UserRead = {
          id: "33333333-3333-4333-8333-333333333333",
          tenant_id: ADMIN_PRINCIPAL.tenant_id,
          username: body.username,
          display_name: body.display_name,
          role: body.role as UserRead["role"],
          is_active: true,
          created_at: "2026-12-13T10:15:00Z",
        };
        usersList = [...usersList, created];
        return new Response(JSON.stringify(created), { status: 201 });
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });

    render(<AdminOperatorManager principalOverride={ADMIN_PRINCIPAL} />);
    await waitFor(() => expect(screen.getByTestId("user-row-admin_1")).toBeInTheDocument());

    // Invalid input validation (short username & password)
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "a" } });
    fireEvent.change(screen.getByLabelText("Initial Password"), { target: { value: "short" } });
    fireEvent.click(screen.getByRole("button", { name: "Provision Operator" }));
    expect(screen.getByText(/Username must be between 2 and 128/i)).toBeInTheDocument();
    expect(screen.getByText(/Password must be between 8 and 256/i)).toBeInTheDocument();

    // Valid provision submission
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "manager_priya" } });
    fireEvent.change(screen.getByLabelText("Display Name"), { target: { value: "Priya Sharma" } });
    fireEvent.change(screen.getByLabelText("Initial Password"), {
      target: { value: "StrongPassword123!" },
    });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "support_manager" } });
    fireEvent.click(screen.getByRole("button", { name: "Provision Operator" }));

    await waitFor(() =>
      expect(screen.getByTestId("provision-success")).toHaveTextContent("@manager_priya"),
    );

    // Password cleared immediately after success & never stored in browser storage
    expect((screen.getByLabelText("Initial Password") as HTMLInputElement).value).toBe("");
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    await waitFor(() => expect(screen.getByTestId("user-row-manager_priya")).toBeInTheDocument());

    // Duplicate username 409 conflict
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "agent_sara" } });
    fireEvent.change(screen.getByLabelText("Display Name"), { target: { value: "Duplicate" } });
    fireEvent.change(screen.getByLabelText("Initial Password"), {
      target: { value: "StrongPassword123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Provision Operator" }));

    await waitFor(() =>
      expect(screen.getByTestId("provision-error")).toHaveTextContent("Duplicate operator (409)"),
    );
    expect(fetchSpy).toHaveBeenCalled();
  });

  it("denies non-admin operators cleanly and preserves backend 403 on provisioning", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const { unmount } = render(<AdminOperatorManager principalOverride={OPS_PRINCIPAL} />);

    expect(screen.getByTestId("admin-access-denied")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
    unmount();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/backend/users") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify(INITIAL_USERS), { status: 200 });
      }
      if (url === "/api/backend/users" && init?.method === "POST") {
        return new Response(JSON.stringify({ detail: "Admin privilege required" }), { status: 403 });
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });

    render(<AdminOperatorManager principalOverride={ADMIN_PRINCIPAL} />);
    await waitFor(() => expect(screen.getByTestId("user-row-admin_1")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "new_op" } });
    fireEvent.change(screen.getByLabelText("Display Name"), { target: { value: "New Op" } });
    fireEvent.change(screen.getByLabelText("Initial Password"), {
      target: { value: "StrongPassword123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Provision Operator" }));

    await waitFor(() =>
      expect(screen.getByTestId("admin-access-denied")).toHaveTextContent("Admin privilege required"),
    );
  });
});
