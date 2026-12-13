import type { UserRole } from "./types";

export interface NavItem {
  id: string;
  label: string;
  href: string;
  description: string;
  /** Presentation-only convenience filter; FastAPI enforces actual RBAC server-side. */
  roles: readonly UserRole[];
}

export const DASHBOARD_NAV_ITEMS: readonly NavItem[] = [
  {
    id: "queue",
    label: "Queue",
    href: "/",
    description: "Prioritised complaint queue (P0-P4)",
    roles: ["support_agent", "support_manager", "ops_lead", "admin"],
  },
  {
    id: "approvals",
    label: "Approvals",
    href: "/approvals",
    description: "Human-in-the-loop action approvals",
    roles: ["support_agent", "support_manager", "ops_lead", "admin"],
  },
  {
    id: "assistant",
    label: "Assistant",
    href: "/assistant",
    description: "QueueMind Eve AI operations assistant",
    roles: ["support_agent", "support_manager", "ops_lead", "admin"],
  },
  {
    id: "audit",
    label: "Audit",
    href: "/audit",
    description: "Tamper-evident hash-chained audit logs",
    roles: ["ops_lead", "admin"],
  },
  {
    id: "admin",
    label: "Admin",
    href: "/admin",
    description: "Tenant operator directory & provisioning",
    roles: ["admin"],
  },
];

export function getVisibleNavItems(role: UserRole): readonly NavItem[] {
  return DASHBOARD_NAV_ITEMS.filter((item) => item.roles.includes(role));
}

export function formatRoleLabel(role: UserRole): string {
  switch (role) {
    case "support_agent":
      return "Support Agent";
    case "support_manager":
      return "Support Manager";
    case "ops_lead":
      return "Ops Lead";
    case "admin":
      return "Admin";
  }
}
