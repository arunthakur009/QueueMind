import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuditExplorer } from "@/components/audit/AuditExplorer";
import type { AuditLogListResponse, OperatorPrincipal } from "@/lib/types";

const OPS_PRINCIPAL: OperatorPrincipal = {
  user_id: "11111111-1111-4111-8111-111111111111",
  tenant_id: "tttttttt-tttt-4ttt-8ttt-tttttttttttt",
  tenant_slug: "default",
  username: "ops_lead",
  display_name: "Ops Lead",
  role: "ops_lead",
};

const MANAGER_PRINCIPAL: OperatorPrincipal = {
  ...OPS_PRINCIPAL,
  username: "manager_1",
  role: "support_manager",
};

const CASE_UUID = "33333333-3333-4333-8333-333333333333";

const SAMPLE_PAGE: AuditLogListResponse = {
  total: 30,
  limit: 25,
  offset: 0,
  items: [
    {
      id: "audit-1",
      tenant_id: OPS_PRINCIPAL.tenant_id,
      case_id: CASE_UUID,
      actor_type: "HUMAN",
      actor_id: "manager_1",
      action: "CASE_STATUS_UPDATED",
      target_type: "case",
      target_id: "CASE-0003",
      details: { new_status: "IN_PROGRESS", secret: "must-never-show" },
      sequence_number: 10,
      prev_hash: "prevhash1234",
      record_hash: "currhash5678",
      created_at: "2026-12-13T09:30:00Z",
    },
    {
      id: "audit-2",
      tenant_id: OPS_PRINCIPAL.tenant_id,
      case_id: null,
      actor_type: "SYSTEM",
      actor_id: "seed",
      action: "USER_PROVISIONED",
      target_type: "user",
      target_id: "ops_lead",
      details: { role: "ops_lead" },
      sequence_number: 9,
      prev_hash: "genesisprev",
      record_hash: "currhash1234",
      created_at: "2026-12-13T09:00:00Z",
    },
  ],
};

describe("Stage 5 Deliverable B — Global Audit Explorer", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders paginated audit logs, detail view with secret redaction, filtering, and pagination", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/backend/audit/logs")) {
        return new Response(JSON.stringify(SAMPLE_PAGE), { status: 200 });
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(<AuditExplorer principalOverride={OPS_PRINCIPAL} />);

    await waitFor(() => expect(screen.getByTestId("audit-row-audit-1")).toBeInTheDocument());
    expect(screen.getByTestId("audit-row-audit-1")).toHaveTextContent("CASE_STATUS_UPDATED");
    expect(screen.getByTestId("audit-row-audit-1")).toHaveTextContent("2026-12-13 09:30:00 UTC");
    expect(screen.getByTestId("audit-page-indicator")).toHaveTextContent("Page 1 of 2");

    // Selected detail redacts secret
    const detailPanel = screen.getByTestId("audit-detail-panel");
    expect(detailPanel).toHaveTextContent("[REDACTED]");
    expect(detailPanel).not.toHaveTextContent("must-never-show");

    // Select second row updates detail panel
    fireEvent.click(screen.getByTestId("audit-row-audit-2"));
    expect(detailPanel).toHaveTextContent("USER_PROVISIONED");

    // Invalid Case UUID blocked cleanly with validation error
    fireEvent.change(screen.getByLabelText("Case UUID"), { target: { value: "CASE-0003" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply Filters" }));
    expect(screen.getByText(/requires a valid Case UUID/i)).toBeInTheDocument();

    // Valid filters trigger server query
    fireEvent.change(screen.getByLabelText("Case UUID"), { target: { value: CASE_UUID } });
    fireEvent.change(screen.getByLabelText(/Action/i), { target: { value: "CASE_STATUS_UPDATED" } });
    fireEvent.change(screen.getByLabelText(/Actor ID/i), { target: { value: "manager_1" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply Filters" }));

    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining(`/api/backend/audit/logs?action=CASE_STATUS_UPDATED&case_id=${CASE_UUID}&actor_id=manager_1`),
        expect.any(Object),
      ),
    );

    // Next page sends offset=25
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("offset=25"),
        expect.any(Object),
      ),
    );
  });

  it("interprets /audit/verify explicit validity flag rather than HTTP 200 and surfaces chain errors", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/backend/audit/logs")) {
        return new Response(JSON.stringify({ items: [], total: 0, limit: 25, offset: 0 }), {
          status: 200,
        });
      }
      if (url === "/api/backend/audit/verify") {
        return new Response(
          JSON.stringify({
            valid: false,
            checked_count: 14,
            errors: ["Sequence 8 record_hash mismatch", "Sequence 9 prev_hash mismatch"],
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });

    render(<AuditExplorer principalOverride={OPS_PRINCIPAL} />);
    await waitFor(() => expect(screen.getByTestId("audit-empty")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Verify Hash Chain" }));
    await waitFor(() =>
      expect(screen.getByTestId("audit-verify-result")).toHaveTextContent("Hash-Chain Integrity Failed"),
    );
    expect(screen.getByTestId("audit-verify-result")).toHaveTextContent("Entries checked: 14");
    expect(screen.getByTestId("audit-verify-result")).toHaveTextContent(
      "Sequence 8 record_hash mismatch",
    );

    // Now return valid: true
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ valid: true, checked_count: 14, errors: [] }), { status: 200 }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Verify Hash Chain" }));
    await waitFor(() =>
      expect(screen.getByTestId("audit-verify-result")).toHaveTextContent("Hash-Chain Integrity Verified"),
    );
  });

  it("denies non-ops/non-admin roles cleanly and preserves backend 403 responses", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const { unmount } = render(<AuditExplorer principalOverride={MANAGER_PRINCIPAL} />);

    expect(screen.getByTestId("audit-access-denied")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
    unmount();

    // Backend 403 returned to an allowed role is preserved cleanly
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Audit access forbidden by FastAPI RBAC" }), {
        status: 403,
      }),
    );
    render(<AuditExplorer principalOverride={OPS_PRINCIPAL} />);
    await waitFor(() =>
      expect(screen.getByTestId("audit-access-denied")).toHaveTextContent("Audit access forbidden by FastAPI RBAC"),
    );
  });

  it("surfaces verification network/HTTP failures cleanly", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/backend/audit/logs")) {
        return new Response(JSON.stringify({ items: [], total: 0, limit: 25, offset: 0 }), {
          status: 200,
        });
      }
      return new Response(JSON.stringify({ detail: "Audit verification unavailable" }), {
        status: 503,
      });
    });

    render(<AuditExplorer principalOverride={OPS_PRINCIPAL} />);
    await waitFor(() => expect(screen.getByTestId("audit-empty")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Verify Hash Chain" }));
    await waitFor(() =>
      expect(screen.getByTestId("audit-verify-error")).toHaveTextContent("HTTP 503"),
    );
  });
});
