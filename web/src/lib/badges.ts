import type {
  ApprovalStatus,
  CaseCategory,
  CaseStatus,
  Channel,
  Priority,
  SupportTeam,
  UserRole,
} from "./types";

export const PRIORITY_OPTIONS: readonly Priority[] = [
  "P0_CRITICAL",
  "P1_HIGH",
  "P2_ELEVATED",
  "P3_NORMAL",
  "P4_LOW",
  "UNCLASSIFIED",
];

export const CASE_STATUS_OPTIONS: readonly CaseStatus[] = [
  "NEW",
  "TRIAGED",
  "ASSIGNED",
  "IN_PROGRESS",
  "AWAITING_CUSTOMER",
  "AWAITING_APPROVAL",
  "ESCALATED",
  "RESOLVED",
  "CLOSED",
];

export const CASE_CATEGORY_OPTIONS: readonly CaseCategory[] = [
  "PRODUCT_SAFETY",
  "LEGAL",
  "FRAUD",
  "PRODUCT_DEFECT",
  "DELIVERY",
  "REFUND",
  "CANCELLATION",
  "INSTALLATION",
  "GENERAL",
];

export const SUPPORT_TEAM_OPTIONS: readonly SupportTeam[] = [
  "triage",
  "safety_escalation",
  "legal_compliance",
  "fraud_risk",
  "product_support",
  "orders_fulfillment",
  "refunds_billing",
];

export const APPROVER_ROLES: ReadonlySet<UserRole> = new Set([
  "support_manager",
  "ops_lead",
  "admin",
]);

export const OPS_AUDIT_ROLES: ReadonlySet<UserRole> = new Set(["ops_lead", "admin"]);

export const USER_ROLE_OPTIONS: readonly UserRole[] = [
  "support_agent",
  "support_manager",
  "ops_lead",
  "admin",
];

const SENSITIVE_AUDIT_KEY_PATTERN = /(password|secret|token|authorization|api_key|jwt)/i;

export function sanitizeAuditDetails(details: Record<string, unknown>): Record<string, unknown> {
  const sanitized: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(details)) {
    if (SENSITIVE_AUDIT_KEY_PATTERN.test(key)) {
      sanitized[key] = "[REDACTED]";
    } else if (value && typeof value === "object" && !Array.isArray(value)) {
      sanitized[key] = sanitizeAuditDetails(value as Record<string, unknown>);
    } else {
      sanitized[key] = value;
    }
  }
  return sanitized;
}

export function canOperateApprovals(role: UserRole): boolean {
  return APPROVER_ROLES.has(role);
}

export function canAccessGlobalAudit(role: UserRole): boolean {
  return OPS_AUDIT_ROLES.has(role);
}

export function getPriorityMeta(priority: Priority): {
  short: string;
  label: string;
  badgeClass: string;
  rowClass: string;
} {
  switch (priority) {
    case "P0_CRITICAL":
      return {
        short: "P0",
        label: "P0 Critical Safety",
        badgeClass: "border border-red-300 bg-red-600 text-white font-semibold",
        rowClass: "border-l-4 border-l-red-600 bg-red-50/60 hover:bg-red-50",
      };
    case "P1_HIGH":
      return {
        short: "P1",
        label: "P1 High Risk",
        badgeClass: "border border-orange-300 bg-orange-100 text-orange-900 font-semibold",
        rowClass: "border-l-4 border-l-orange-500 bg-orange-50/30 hover:bg-orange-50/60",
      };
    case "P2_ELEVATED":
      return {
        short: "P2",
        label: "P2 Elevated",
        badgeClass: "border border-amber-300 bg-amber-100 text-amber-900 font-medium",
        rowClass: "hover:bg-slate-50",
      };
    case "P3_NORMAL":
      return {
        short: "P3",
        label: "P3 Normal",
        badgeClass: "border border-sky-200 bg-sky-50 text-sky-800 font-medium",
        rowClass: "hover:bg-slate-50",
      };
    case "P4_LOW":
      return {
        short: "P4",
        label: "P4 Low",
        badgeClass: "border border-slate-200 bg-slate-100 text-slate-700 font-medium",
        rowClass: "hover:bg-slate-50",
      };
    case "UNCLASSIFIED":
      return {
        short: "N/A",
        label: "Unclassified",
        badgeClass: "border border-slate-200 bg-white text-slate-500",
        rowClass: "hover:bg-slate-50",
      };
  }
}

export function getStatusBadgeClass(status: CaseStatus): string {
  switch (status) {
    case "ESCALATED":
      return "border border-red-200 bg-red-50 text-red-800";
    case "AWAITING_APPROVAL":
      return "border border-amber-200 bg-amber-50 text-amber-800";
    case "IN_PROGRESS":
    case "ASSIGNED":
      return "border border-blue-200 bg-blue-50 text-blue-800";
    case "RESOLVED":
    case "CLOSED":
      return "border border-emerald-200 bg-emerald-50 text-emerald-800";
    default:
      return "border border-slate-200 bg-slate-100 text-slate-700";
  }
}

export function getApprovalStatusBadgeClass(status: ApprovalStatus): string {
  switch (status) {
    case "PENDING":
      return "border border-amber-300 bg-amber-100 text-amber-900";
    case "APPROVED":
      return "border border-emerald-300 bg-emerald-100 text-emerald-900";
    case "REJECTED":
      return "border border-red-300 bg-red-100 text-red-900";
    case "CANCELLED":
      return "border border-slate-300 bg-slate-100 text-slate-700";
  }
}

export function formatEnumLabel(value: string): string {
  return value
    .toLowerCase()
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

export function formatChannelLabel(channel: Channel): string {
  switch (channel) {
    case "email":
      return "Email";
    case "website_chat":
      return "Website Chat";
    case "instagram":
      return "Instagram";
    case "x":
      return "X (Twitter)";
  }
}

export function formatTimestamp(isoString: string | null | undefined): string {
  if (!isoString) {
    return "—";
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return date.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

export const SAFETY_RISK_TYPES: ReadonlySet<string> = new Set([
  "ELECTRICAL_HAZARD",
  "FIRE_HAZARD",
  "PHYSICAL_INJURY",
  "PRODUCT_SAFETY",
]);
